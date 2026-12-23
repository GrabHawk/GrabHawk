"""Language packs for the GrabHawk interface.

English, Roman Urdu and Urdu live inside ui.html. Every other language is a JSON pack:

    {"code": "hi", "name": "हिन्दी", "en_name": "Hindi", "dir": "ltr", "speech": "hi-IN",
     "strings": {"nav.home": "होम", ...}}

Built-in packs ship in the app's lang/ folder. Packs the user makes with the AI helper
are saved in ~/.grabhawk/lang/ and are listed next to the built-in ones.
Missing strings fall back to English, so a half-finished pack still works.
"""
import json
import os
import re
import threading
import time

CODE_RE = re.compile(r"^[a-z]{2,3}(?:-[a-z0-9]{2,8})?$")
SPEECH_RE = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})?$")
BUILTIN = ("en", "ro", "ur")          # inside ui.html
MAX_PACK_BYTES = 600_000
MAX_VALUE = 700

_cache = {"key": None, "packs": {}}
_lock = threading.Lock()


def _clean_value(v):
    """Pack text is shown as text, never as HTML; angle brackets and control characters are removed anyway."""
    v = re.sub(r"[<>\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(v))
    return v[:MAX_VALUE]


def load_master(dirs):
    for d in dirs:
        p = os.path.join(d, "en.json")
        if os.path.isfile(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    m = json.load(f)
                if isinstance(m, dict) and isinstance(m.get("strings"), dict):
                    return {str(k): str(v) for k, v in m["strings"].items()}
            except (OSError, ValueError):
                pass
    return {}


def clean_pack(raw, master):
    """Validate a pack. Returns the clean pack or None. Only keys the app knows are kept."""
    if not isinstance(raw, dict):
        return None
    code = str(raw.get("code") or "").lower()
    if not CODE_RE.match(code) or code in BUILTIN:
        return None
    strings = raw.get("strings")
    if not isinstance(strings, dict):
        return None
    clean = {}
    for k, v in strings.items():
        k = str(k)
        if (not master or k in master) and isinstance(v, str) and v.strip():
            val = _clean_value(v)
            if master and "{" in master[k]:
                # placeholders such as {n} must survive the translation, otherwise use English
                if set(re.findall(r"\{[a-z0-9_]+\}", master[k])) - set(re.findall(r"\{[a-z0-9_]+\}", val)):
                    continue
            clean[k] = val
    if not clean:
        return None
    name = _clean_value(raw.get("name") or code)[:40]
    en_name = _clean_value(raw.get("en_name") or name)[:40]
    speech = str(raw.get("speech") or code)
    return {"code": code, "name": name, "en_name": en_name, "dir": "rtl" if raw.get("dir") == "rtl" else "ltr",
            "speech": speech if SPEECH_RE.match(speech) else code, "strings": clean,
            "ai": bool(raw.get("ai")), "draft": bool(raw.get("draft")), "coverage": round(len(clean) / max(1, len(master)), 3) if master else 1.0}


def packs(dirs):
    """All valid packs found in dirs (later dirs win on the same code). Cached until a file changes."""
    files = []
    for d in dirs:
        try:
            for n in sorted(os.listdir(d)):
                if n.endswith(".json") and n != "en.json":
                    p = os.path.join(d, n)
                    try:
                        st = os.stat(p)
                    except OSError:
                        continue
                    if st.st_size <= MAX_PACK_BYTES:
                        files.append((p, st.st_mtime, st.st_size))
        except OSError:
            continue
    key = tuple(files)
    with _lock:
        if _cache["key"] == key:
            return _cache["packs"]
        master = load_master(dirs)
        out = {}
        for p, _m, _s in files:
            try:
                with open(p, "r", encoding="utf-8") as f:
                    pk = clean_pack(json.load(f), master)
            except (OSError, ValueError):
                pk = None
            if pk:
                out[pk["code"]] = pk
        _cache.update(key=key, packs=out)
        return out


def listing(dirs, using=""):
    """The languages to choose from. One that covers only a part of the app is left out (half of the page would stay English),
    unless a person made it themselves or is using it now."""
    need = 0.95 * len(load_master(dirs))
    return sorted(({k: v for k, v in p.items() if k != "strings"} for p in packs(dirs).values()
                   if len(p["strings"]) >= need or p.get("ai") or p["code"] == using), key=lambda p: p["en_name"].lower())


def slug_for(name):
    """A code for a language the user typed (e.g. "Swahili" -> "xx-swahili"); xx- marks it as user-made."""
    s = re.sub(r"[^a-z0-9]+", "", str(name).lower())[:8]
    return "xx-" + (s if len(s) >= 2 else "lang")


# ---------- making a pack with the AI helper ----------
MAKE = {"state": "idle", "done": 0, "total": 0, "msg": "", "code": ""}

SYSTEM = ("You translate the interface of a desktop app called GrabHawk (a video downloader, converter, subtitle and Shorts clip maker). "
          "Translate every value of the JSON object you get into the language the user names. Keep the keys exactly. "
          "Keep placeholders like {n}, {mb}, {s}, {d}, {t} unchanged. Keep product names (GrabHawk, YouTube, TikTok, FFmpeg, yt-dlp, MP3, MP4, Deno) unchanged. "
          "Use short, plain, friendly words a first-time computer user understands. Reply with one JSON object only, no notes.")


def make_pack(name, master, cfg, out_dir, post, providers, on_progress=None, batch=60, timeout=180):
    """Translate the master strings with the user's AI helper and save the pack. Returns the pack code."""
    name = _clean_value(name).strip()[:40]
    if len(name) < 2:
        raise ValueError("Type the name of the language.")
    if not master:
        raise RuntimeError("The English master file (lang/en.json) is missing.")
    base = cfg["url"] if cfg["provider"] == "custom" else providers[cfg["provider"]]
    keys = list(master)
    got = {}
    native, rtl = name, False
    for i in range(0, len(keys), batch):
        part = {k: master[k] for k in keys[i:i + batch]}
        body = {"model": cfg["model"], "temperature": 0.2, "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": f"Language: {name}\n\n" + json.dumps(part, ensure_ascii=False)}]}
        reply = None
        for attempt in range(2):
            try:
                data = post(base, cfg["key"], body, timeout)
                text = str(data["choices"][0]["message"]["content"])
                a, b = text.find("{"), text.rfind("}")
                reply = json.loads(text[a:b + 1])
                break
            except Exception:
                if attempt:
                    raise RuntimeError("The AI helper did not answer properly. Check the AI key in Clips > Clip settings > AI and try again.")
                time.sleep(2)
        for k, v in (reply or {}).items():
            if k in part and isinstance(v, str) and v.strip():
                got[k] = v
        if on_progress:
            on_progress(min(len(keys), i + batch), len(keys))
    # ask once for the language's own name and writing direction
    try:
        data = post(base, cfg["key"], {"model": cfg["model"], "temperature": 0, "messages": [
            {"role": "user", "content": f'For the language "{name}", reply only with JSON: {{"native_name": "<its name written in that language>", '
                                        f'"rtl": <true if it is written right to left>, "bcp47": "<BCP 47 code or empty>"}}'}]}, 60)
        text = str(data["choices"][0]["message"]["content"])
        info = json.loads(text[text.find("{"):text.rfind("}") + 1])
        native = _clean_value(info.get("native_name") or name)[:40] or name
        rtl = bool(info.get("rtl"))
        speech = str(info.get("bcp47") or "")
    except Exception:
        speech = ""
    code = slug_for(name)
    pack = {"code": code, "name": native, "en_name": name, "dir": "rtl" if rtl else "ltr",
            "speech": speech if SPEECH_RE.match(speech) else "", "ai": True, "strings": got}
    pk = clean_pack(pack, master)
    if not pk or pk["coverage"] < 0.6:
        raise RuntimeError("The AI helper translated too little of the app. Try a stronger model.")
    os.makedirs(out_dir, exist_ok=True)
    tmp = os.path.join(out_dir, code + ".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(pack, f, ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(out_dir, code + ".json"))
    return code
