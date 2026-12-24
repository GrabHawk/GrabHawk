"""Speech to text with word times, through sherpa-onnx (the engine the clip studio uses too; it runs on Windows without
the Visual C++ and HuggingFace problems of the older engine).

English: NVIDIA Parakeet TDT 0.6b, which gives the exact time of every word.
Every other language (Urdu, Hindi, ...): Whisper large v3 turbo, or a smaller one on a small computer. Its exported models give no word times, so the sound is cut at
quiet moments into short pieces (4-9 s) and the words of each piece are spread over the part of it where someone
speaks. Captions land close to the words, not to the exact syllable.

The speech parts (chunking, Parakeet word joining, the Windows long-path loader, the model download) are shared
with the clip studio (studio/transcribe.py and studio/fetch_model.py); see docs/THIRD_PARTY_NOTICES.txt.
Models come from the sherpa-onnx GitHub releases and are checked against a SHA-256 before use."""
import hashlib
import os
import re
import shutil
import sys
import tarfile
import threading
import urllib.request
import wave

RELEASES = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
SPEC = {   # key: (folder name, sha256 of the .tar.bz2, size in MB, the files that are kept)
    "en": ("sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8", "6fc4426b54aa549a0019b8a75b8dea59164e71790a37ac56a045ad57f915f714", 482,
           ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt")),
    "tiny": ("sherpa-onnx-whisper-tiny", "c46116994e539aa165266d96b325252728429c12535eb9d8b6a2b10f129e66b1", 116,
             ("tiny-encoder.int8.onnx", "tiny-decoder.int8.onnx", "tiny-tokens.txt")),
    "base": ("sherpa-onnx-whisper-base", "911b2083efd7c0dca2ac3b358b75222660dc09fb716d64fbfc417ba6c99ff3de", 208,
             ("base-encoder.int8.onnx", "base-decoder.int8.onnx", "base-tokens.txt")),
    "small": ("sherpa-onnx-whisper-small", "486a46afbb7ba798507190ffe02fea2dd726049af212e774537efac6afb210a6", 640,
              ("small-encoder.int8.onnx", "small-decoder.int8.onnx", "small-tokens.txt")),
    # Large v3 turbo. Measured on Urdu speech, words wrong: base 44 in 100, small 24, turbo 11, as quick as small and a smaller download.
    "turbo": ("sherpa-onnx-whisper-turbo", "b11acbbcd660b44a8e0df33724feb5aaa709cf65668f2823d59f656312544f22", 564,
              ("turbo-encoder.int8.onnx", "turbo-decoder.int8.onnx", "turbo-tokens.txt")),
}
CPUS = os.cpu_count() or 4
THREADS = max(2, min(8, CPUS - 1))

_lib = {"mod": None, "err": None}
_lib_lock = threading.Lock()
_dl_lock = threading.Lock()
_rec_lock = threading.Lock()
_recs = {}


class Cancelled(Exception):
    pass


# ------------------------------------------------------------------ loading the library
def _load_sherpa():
    """On Windows a library whose full path is over 260 characters cannot load ("DLL load failed ... too long").
    Then it is loaded through the folder's short name, or from a copy in a short folder."""
    try:
        import sherpa_onnx
        return sherpa_onnx
    except ImportError as e:
        if os.name != "nt" or "too long" not in str(e).lower():
            raise
        first = e
    import ctypes
    import importlib
    import importlib.util

    def forget():
        for k in [m for m in sys.modules if m == "sherpa_onnx" or m.startswith("sherpa_onnx.")]:
            del sys.modules[k]
        importlib.invalidate_caches()

    def load_from(folder):
        forget()
        sys.path.insert(0, folder)
        try:
            return importlib.import_module("sherpa_onnx")
        except ImportError:
            sys.path.remove(folder)
            forget()
            return None

    forget()
    spec = importlib.util.find_spec("sherpa_onnx")
    pkg = os.path.dirname(spec.origin) if spec and spec.origin else None
    if not pkg:
        raise first
    buf = ctypes.create_unicode_buffer(1024)
    parent = os.path.dirname(pkg)
    if ctypes.windll.kernel32.GetShortPathNameW(parent, buf, 1024) and len(buf.value) < len(parent):
        mod = load_from(buf.value)
        if mod:
            return mod
    base = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "GrabHawk", "lib")
    stamp = os.path.join(base, "sherpa_onnx.from")
    want = f"{pkg}|{os.stat(os.path.join(pkg, '__init__.py')).st_mtime_ns}"
    try:
        old = open(stamp, encoding="utf-8").read() if os.path.isfile(stamp) else ""
        if not os.path.isdir(os.path.join(base, "sherpa_onnx")) or old != want:
            shutil.rmtree(os.path.join(base, "sherpa_onnx"), ignore_errors=True)
            shutil.copytree(pkg, os.path.join(base, "sherpa_onnx"))
            with open(stamp, "w", encoding="utf-8") as f:
                f.write(want)
        mod = load_from(base)
        if mod:
            return mod
    except OSError:
        pass
    raise RuntimeError("SPEECH_DEEP_FOLDER: GrabHawk is in a folder too deep for Windows to load the speech engine from. Move the GrabHawk "
                       "folder somewhere short, like C:\\GrabHawk, and start it again.") from first


def sherpa():
    with _lib_lock:
        if _lib["mod"] is None:
            _lib["mod"] = _load_sherpa()
        return _lib["mod"]


def available():
    """Is sherpa-onnx installed? (Checked without loading it.)"""
    import importlib.util
    try:
        return importlib.util.find_spec("sherpa_onnx") is not None
    except (ImportError, ValueError):
        return False


# ------------------------------------------------------------------ models
def folder(model_dir, key):
    return os.path.join(model_dir, "sherpa", SPEC[key][0])


def ready(model_dir, key):
    d = folder(model_dir, key)
    try:
        return all(os.path.getsize(os.path.join(d, f)) > 1000 for f in SPEC[key][3])
    except OSError:
        return False


def status(model_dir):
    return {k: ready(model_dir, k) for k in SPEC}


def ensure(model_dir, key, on_status=None, cancelled=None):
    """The model's folder, downloading it once if needed: from GitHub, checked against its SHA-256, unpacked next to
    where it lives and moved into place only when whole, keeping only the files that are used."""
    if key not in SPEC:
        key = "base"
    if ready(model_dir, key):
        return folder(model_dir, key)
    name, sha, mb, keep = SPEC[key]
    with _dl_lock:
        if ready(model_dir, key):
            return folder(model_dir, key)
        root = os.path.join(model_dir, "sherpa")
        os.makedirs(root, exist_ok=True)
        if shutil.disk_usage(root).free < (mb * 2 + 200) * 1e6:
            raise RuntimeError(f"SPEECH_MODEL_FAILED:disk: not enough free space ({mb * 2} MB needed)")
        tmp, part = os.path.join(root, name + ".tar.bz2.part"), os.path.join(root, name + ".unpacking")
        try:
            h = hashlib.sha256()
            req = urllib.request.Request(RELEASES + name + ".tar.bz2", headers={"User-Agent": "GrabHawk"})
            # The address is a fixed https GitHub release link (see RELEASES), never user input.
            with urllib.request.urlopen(req, timeout=30) as r, open(tmp, "wb") as f:  # nosec B310
                total = int(r.headers.get("Content-Length") or mb * 1e6)
                got = 0
                while True:
                    if cancelled and cancelled():
                        raise Cancelled()
                    b = r.read(1 << 20)
                    if not b:
                        break
                    f.write(b)
                    h.update(b)
                    got += len(b)
                    if on_status:
                        on_status(f"Downloading the speech model, one time only: {int(got / 1e6)} of about {int(total / 1e6)} MB")
            if h.hexdigest() != sha:
                raise RuntimeError("SPEECH_MODEL_FAILED:blocked: the download was damaged or changed (checksum does not match)")
            if on_status:
                on_status("Unpacking the speech model")
            shutil.rmtree(part, ignore_errors=True)
            os.makedirs(part)
            with tarfile.open(tmp, "r:bz2") as t:
                for m in t.getmembers():
                    base = m.name.rsplit("/", 1)[-1]
                    if m.isfile() and base in keep and m.name in (f"{name}/{base}", base):
                        src = t.extractfile(m)
                        with open(os.path.join(part, base), "wb") as out:
                            shutil.copyfileobj(src, out)
            if not all(os.path.isfile(os.path.join(part, f)) for f in keep):
                raise RuntimeError("SPEECH_MODEL_FAILED:broken: the download did not contain the model")
            shutil.rmtree(folder(model_dir, key), ignore_errors=True)
            os.replace(part, folder(model_dir, key))
        except Cancelled:
            raise
        except RuntimeError:
            raise
        except OSError as e:
            low = str(e).lower()
            kind = "disk" if "no space" in low or "errno 28" in low else "offline" if any(
                k in low for k in ("getaddrinfo", "name or service", "network is unreachable", "failed to resolve")) else "blocked"
            raise RuntimeError(f"SPEECH_MODEL_FAILED:{kind}: {type(e).__name__}: {str(e)[:200]}") from e
        finally:
            for p in (tmp,):
                try:
                    os.remove(p)
                except OSError:
                    pass
            shutil.rmtree(part, ignore_errors=True)
    return folder(model_dir, key)


def _recognizer(model_dir, key, language="", task="transcribe"):
    k = (key, language, task)
    with _rec_lock:
        if k in _recs:
            return _recs[k]
        if key != "en":       # one Whisper at a time: finding the language and writing it used to keep two copies (1.5 GB each)
            for old in [x for x in _recs if x[0] != "en"]:
                del _recs[old]
        s = sherpa()
        d = folder(model_dir, key)
        if key == "en":
            rec = s.OfflineRecognizer.from_transducer(
                encoder=os.path.join(d, "encoder.int8.onnx"), decoder=os.path.join(d, "decoder.int8.onnx"),
                joiner=os.path.join(d, "joiner.int8.onnx"), tokens=os.path.join(d, "tokens.txt"), num_threads=THREADS,
                sample_rate=16000, feature_dim=80, decoding_method="greedy_search", model_type="nemo_transducer", provider="cpu")
        else:
            rec = s.OfflineRecognizer.from_whisper(
                encoder=os.path.join(d, f"{key}-encoder.int8.onnx"), decoder=os.path.join(d, f"{key}-decoder.int8.onnx"),
                tokens=os.path.join(d, f"{key}-tokens.txt"), language=language, task=task, num_threads=THREADS)
        _recs[k] = rec
        return rec


# ------------------------------------------------------------------ audio
def read_wav(path):
    import numpy as np
    with wave.open(path, "rb") as w:
        if w.getsampwidth() != 2:
            raise RuntimeError("expected 16-bit sound")
        ch, sr = w.getnchannels(), w.getframerate()
        a = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1).astype(np.int16)
    if sr != 16000:
        raise RuntimeError("expected 16 kHz sound")
    return a


def _rms(a, hop=800):
    import numpy as np
    n = len(a) // hop
    if not n:
        return np.zeros(0, dtype=np.float32)
    out = np.empty(n, dtype=np.float32)
    for i in range(0, n, 12000):          # ten minutes at a time: an hour of sound does not need a gigabyte
        j = min(n, i + 12000)
        x = floats(a[i * hop:j * hop]).reshape(j - i, hop)
        out[i:j] = np.sqrt((x * x).mean(axis=1))
    return out


def floats(seg):
    """Sound as the models want it, -1 to 1. A whole recording is kept as the small whole numbers it came in."""
    import numpy as np
    return seg.astype(np.float32) / 32768.0 if seg.dtype == np.int16 else seg


def chunks(a, lo, hi):
    """Pieces of lo..hi seconds, cut at the quietest moment, so words are not cut in half."""
    import numpy as np
    sr, hop = 16000, 800
    n = len(a)
    rms = _rms(a, hop)
    pos = 0
    while pos < n:
        if n - pos <= hi * sr:
            yield pos, n
            return
        lo_f, hi_f = (pos + int(lo * sr)) // hop, (pos + int(hi * sr)) // hop
        cut = (lo_f + int(np.argmin(rms[lo_f:hi_f]))) * hop + hop // 2
        yield pos, cut
        pos = cut


def _speech(seg):
    import numpy as np
    seg = floats(seg)
    return len(seg) >= 4800 and float(np.sqrt((seg ** 2).mean())) >= 0.003


def _parakeet_words(tokens, stamps, a, b):
    out, off, seg_end = [], a / 16000.0, b / 16000.0
    cur, gap = None, False
    for tok, t in zip(tokens, stamps):
        new_word = tok.startswith((" ", "\u2581")) or gap
        piece = tok.replace("\u2581", " ").strip()
        if not piece:
            gap = True
            continue
        gap = False
        punct = all(not c.isalnum() for c in piece)
        if cur is None or (new_word and not punct):
            if cur:
                out.append(cur)
            cur = {"w": piece, "s": round(off + t, 2), "e": round(off + t + 0.12, 2)}
        else:
            cur["w"] += piece
            cur["e"] = round(off + t + 0.12, 2)
    if cur:
        cur["e"] = min(cur["e"], round(seg_end, 2))
        out.append(cur)
    return out


def _spread(text, seg, a):
    """Words of a Whisper piece placed over the part of the piece where someone speaks, longer words longer."""
    import re
    ws = re.findall(r"[^\s,\u060c]+[,\u060c]?", text)
    ws = [w for i, w in enumerate(ws) if i < 2 or not (w.strip(",\u060c") == ws[i - 1].strip(",\u060c") == ws[i - 2].strip(",\u060c"))]  # Whisper loops
    seconds = len(seg) / 16000.0
    if len(ws) > seconds * 6 + 4:  # far more words than anyone can say: a made-up loop, keep the start only
        ws = ws[: int(seconds * 4) + 2]
    if not ws:
        return []
    r = _rms(seg)
    thr = max(0.006, float(r.max()) * 0.12) if len(r) else 0
    on = [i for i, v in enumerate(r) if v >= thr]
    s0 = (on[0] * 800) / 16000.0 if on else 0.0
    s1 = ((on[-1] + 1) * 800) / 16000.0 if on else len(seg) / 16000.0
    weights = [len(w) + 2 for w in ws]
    total, t, out = sum(weights), s0, []
    for w, k in zip(ws, weights):
        d = (s1 - s0) * k / total
        out.append({"w": w, "s": round(a / 16000.0 + t, 2), "e": round(a / 16000.0 + t + d, 2)})
        t += d
    return out


def _finish(words):
    clean = []
    for w in words:
        if clean and clean[-1]["w"] == w["w"] and clean[-1]["s"] == w["s"]:
            continue
        clean.append(w)
    for i, w in enumerate(clean):
        nxt = clean[i + 1]["s"] if i + 1 < len(clean) else w["e"] + 0.4
        w["e"] = round(max(w["s"] + 0.08, min(nxt, max(w["e"], w["s"] + 0.6))), 2)
    return clean


def _long(st):
    """Whisper stops writing after 6 pieces of words for each second. That is plenty for English, but Urdu, Hindi, Arabic and
    others are written with two or three times as many, so every sentence lost its end. Here it may write as much as it needs."""
    try:
        st.set_option("max_tokens_per_second", "28")
    except (AttributeError, RuntimeError, TypeError):      # an older sherpa-onnx has no such option
        pass
    return st


def calm(text):
    """Over music or noise Whisper can write the same few words again and again. Such a run is written once
    (a single word twice: people do say "no no"). A chorus sung two or three times stays."""
    w, out, i = text.split(), [], 0
    while i < len(w):
        cut = None
        for k in range(1, min(12, (len(w) - i) // 4) + 1):
            r = 1
            while w[i + r * k:i + (r + 1) * k] == w[i:i + k]:
                r += 1
            if r >= 4 and (cut is None or r * k > cut[0]):
                cut = (r * k, k, r)
        if cut:
            out += w[i:i + cut[1]] * (2 if cut[1] == 1 else 1)
            i += cut[0]
        else:
            out.append(w[i])
            i += 1
    return " ".join(re.sub(r"(.{1,6}?)\1{5,}", r"\1\1", x) if len(x) > 24 else x for x in out)


def _memory_gb():
    """How much memory this computer has, or 16 when it cannot be read."""
    try:
        if os.name == "nt":
            import ctypes

            class Mem(ctypes.Structure):
                _fields_ = [("size", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in ("total", "b", "c", "d", "e", "f", "g")]
            m = Mem()
            m.size = ctypes.sizeof(Mem)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.total / 1e9
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9
    except (AttributeError, OSError, ValueError):
        return 16.0


def best_for(lang, task="transcribe", asked="base"):
    """The model for one language. Urdu, Hindi and every other language but English get turbo, unless "Fast" was chosen or
    the computer has little memory (it needs about 1.5 GB). Turbo cannot translate, so a translation keeps the others."""
    if task != "transcribe":
        return asked if asked in ("tiny", "base", "small") else "base"
    if asked == "tiny":
        return "tiny"
    if lang == "en" and asked != "small":
        return "base"
    return "turbo" if _memory_gb() > 5.5 else "small"


def spoken(a, model_dir, on_status=None, cancelled=None):
    """The language of a whole recording: asked with a model that is already here, or else with the 208 MB one."""
    key = next((k for k in ("turbo", "small", "base") if ready(model_dir, k)), "base")
    ensure(model_dir, key, on_status, cancelled)
    lang = detect_language(model_dir, a, key)
    return "ur" if lang == "hi" else lang      # spoken Hindi and Urdu are one language; Whisper writes it far better in Urdu mode (tested)


def detect_language(model_dir, a, key="base"):
    """The language that is spoken (Whisper), or ''. A long recording is heard in three places and the most common answer
    counts: an English or Arabic opening no longer decides the language of an Urdu podcast."""
    rec = _recognizer(model_dir, key, "", "transcribe")
    sr, n = 16000, len(a)

    def look(start):
        for x, y in chunks(a[start:start + sr * 120], 15, 28):   # one long look (Whisper hears up to 30 s at once)
            seg = floats(a[start + x:start + y])
            if _speech(seg):
                st = _long(rec.create_stream())
                st.accept_waveform(sr, seg)
                rec.decode_stream(st)
                return (getattr(st.result, "lang", "") or "").strip("<|>").lower()
        return ""
    if n < sr * 90:
        return look(0)
    heard = [x for x in (look(0), look(int(n * 0.4))) if x]
    same = {"hi": "ur"}
    if len(heard) == 2 and same.get(heard[0], heard[0]) == same.get(heard[1], heard[1]):
        return heard[1]
    heard += [x for x in (look(int(n * 0.75)),) if x]
    votes = [same.get(x, x) for x in heard]
    return max(reversed(votes), key=votes.count) if votes else ""


def transcribe(wav, language, task, model, model_dir, on_progress=None, on_status=None, cancelled=None):
    """[{'w','s','e'}...] and the language. English uses Parakeet when its model is here (or English with "Accurate" is chosen);
    other languages, and translation, use Whisper."""
    cancelled = cancelled or (lambda: False)
    on_status = on_status or (lambda m: None)
    on_progress = on_progress or (lambda f, s="": None)
    key = model if model in ("tiny", "base", "small") else "base"
    a = read_wav(wav)
    lang = "" if language in ("", "auto", None) else language
    if not lang:  # found once for the whole video: short pieces on their own guess badly
        on_status("Finding the spoken language")
        lang = spoken(a, model_dir, on_status, cancelled)
    # the big English model (482 MB) only when it is already here or "Accurate" was chosen: a first download stays small
    use_en = task == "transcribe" and lang == "en" and (ready(model_dir, "en") or (language == "en" and key == "small"))
    if use_en:
        ensure(model_dir, "en", on_status, cancelled)
        on_status("Loading the speech model")
        rec = _recognizer(model_dir, "en")
        pieces = [(x, y) for x, y in chunks(a, 12, 24) if _speech(a[x:y])]
        on_status("Listening to the audio")
        words = []
        for i, (x, y) in enumerate(pieces):
            if cancelled():
                raise Cancelled()
            st = rec.create_stream()
            st.accept_waveform(16000, floats(a[x:y]))
            rec.decode_stream(st)
            words += _parakeet_words(list(st.result.tokens), [float(t) for t in st.result.timestamps], x, y)
            on_progress((i + 1) / max(1, len(pieces)), "")
        return _finish(words), "en"
    use = best_for(lang, task, key)
    words, found = listen(a, lang, task, use, model_dir, on_progress, on_status, cancelled)
    if found == "en" and task == "transcribe" and key == "small" and not ready(model_dir, "en"):
        threading.Thread(target=lambda: _quiet_ensure(model_dir, "en"), daemon=True).start()  # better English next time
    return words, found


def listen(a, lang, task, key, model_dir, on_progress=None, on_status=None, cancelled=None):
    """The words of a recording (16 kHz), with one Whisper model."""
    cancelled = cancelled or (lambda: False)
    on_status = on_status or (lambda m: None)
    on_progress = on_progress or (lambda f, s="": None)
    ensure(model_dir, key, on_status, cancelled)
    on_status("Loading the speech model")
    rec = _recognizer(model_dir, key, lang, task)
    pieces = [(x, y) for x, y in chunks(a, 4, 9) if _speech(a[x:y])]
    on_status("Listening to the audio")
    words, langs = [], {}
    for i, (x, y) in enumerate(pieces):
        if cancelled():
            raise Cancelled()
        seg = floats(a[x:y])
        st = _long(rec.create_stream())
        st.accept_waveform(16000, seg)
        rec.decode_stream(st)
        text = calm((st.result.text or "").strip())
        got = (getattr(st.result, "lang", "") or "").strip("<|>").lower()
        if got:
            langs[got] = langs.get(got, 0) + 1
        words += _spread(text, seg, x)
        on_progress((i + 1) / max(1, len(pieces)), "")
    found = lang or (max(langs, key=langs.get) if langs else "")
    return _finish(words), found


def _quiet_ensure(model_dir, key):
    try:
        ensure(model_dir, key)
    except Exception:  # noqa: BLE001 - only a head start for next time
        return
