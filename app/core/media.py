"""GrabHawk media tools: probing, converting, caption files (SRT/VTT/ASS), animated captions, speech-to-text.

Safety rules used everywhere in this module:
  * files must be real local files with a known media extension (no network paths, no system folders)
  * FFmpeg is always started with an argument list (never a shell) and `-protocol_whitelist file`,
    so a hostile file cannot make FFmpeg fetch URLs or read other files
  * text that goes into caption files is stripped of anything that could act as markup
"""
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading

from core import security as sec
from subtitles import speech as og_speech

WIN = sys.platform.startswith("win")
NOWIN = 0x08000000 if WIN else 0
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
VIDEO_EXT = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".wmv", ".flv", ".m4v", ".mpg", ".mpeg", ".ts", ".3gp", ".ogv", ".mts", ".m2ts",
             ".vob", ".f4v", ".asf", ".divx", ".mxf", ".3g2"}
AUDIO_EXT = {".mp3", ".m4a", ".wav", ".flac", ".opus", ".ogg", ".aac", ".wma", ".aiff", ".aif", ".ac3", ".amr", ".mka", ".m4b", ".oga", ".mp2", ".caf", ".dts", ".spx"}
SUB_EXT = {".srt", ".vtt"}
MEDIA_EXT = VIDEO_EXT | AUDIO_EXT
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
VIDEO_FMTS = ("MP4", "MKV", "WEBM", "MOV", "AVI", "WMV", "M4V", "FLV", "TS", "3GP")
AUDIO_FMTS = ("MP3", "M4A", "WAV", "FLAC", "OPUS", "OGG", "AAC", "WMA", "AIFF", "AC3")
FRAME_FMTS = ("JPG", "PNG")   # one picture taken from a video
ALL_FMTS = VIDEO_FMTS + ("GIF",) + AUDIO_FMTS + FRAME_FMTS
EXT = {"OPUS": ".opus"}
RES = {"Original": None, "2160p": 2160, "1440p": 1440, "1080p": 1080, "720p": 720, "480p": 480, "360p": 360}
CRF = {"High": 18, "Balanced": 23, "Small": 28}
VP9 = {"High": 24, "Balanced": 32, "Small": 38}
MPEG4Q = {"High": 2, "Balanced": 4, "Small": 8}
PRESET = {"Fast": "veryfast", "Balanced": "medium", "Slow": "slow"}
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
FONTS = ("Arial", "Segoe UI", "Impact", "Verdana", "Tahoma", "Georgia", "Trebuchet MS", "Comic Sans MS", "Courier New", "Times New Roman")
STYLES = ("classic", "karaoke", "highlight", "pop")
POSITIONS = ("bottom", "low", "middle", "top")
# every language the speech engine (Whisper) understands
LANGS = ('auto', 'en', 'zh', 'de', 'es', 'ru', 'ko', 'fr', 'ja', 'pt', 'tr', 'pl', 'ca', 'nl', 'ar', 'sv', 'it', 'id', 'hi', 'fi', 'vi', 'he', 'uk', 'el', 'ms', 'cs', 'ro', 'da', 'hu', 'ta', 'no', 'th', 'ur', 'hr', 'bg', 'lt', 'la', 'mi', 'ml', 'cy', 'sk', 'te', 'fa', 'lv', 'bn', 'sr', 'az', 'sl', 'kn', 'et', 'mk', 'br', 'eu', 'is', 'hy', 'ne', 'mn', 'bs', 'kk', 'sq', 'sw', 'gl', 'mr', 'pa', 'si', 'km', 'sn', 'yo', 'so', 'af', 'oc', 'ka', 'be', 'tg', 'sd', 'gu', 'am', 'yi', 'lo', 'uz', 'fo', 'ht', 'ps', 'tk', 'nn', 'mt', 'sa', 'lb', 'my', 'bo', 'tl', 'mg', 'as', 'tt', 'haw', 'ln', 'ha', 'ba', 'jw', 'su')
MODELS = ("tiny", "base", "small")
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
TRANSCRIBER = None  # the automatic tests replace this; None means "use faster-whisper"


class Cancelled(Exception):
    pass


def tool(name):
    return shutil.which(name) or next((p for p in (os.path.join(BASE_DIR, name + (".exe" if WIN else "")),) if os.path.isfile(p)), "")


# ------------------------------------------------------------------ files
def clean_media_path(path, exts=MEDIA_EXT, extra_forbidden=(), max_bytes=None):
    p = str(path if path is not None else "").strip().strip('"')
    if not p or len(p) > 400 or sec._CTRL.search(p):
        raise sec.ValidationError("That file path is not valid.")
    if p.startswith(("\\\\", "//")):
        raise sec.ValidationError("Network paths are not allowed. Copy the file to this computer first.")
    real = os.path.realpath(os.path.abspath(os.path.expanduser(p)))
    if os.path.splitext(real)[1].lower() not in exts:
        raise sec.ValidationError("This file type is not supported.")
    if not os.path.isfile(real):
        raise sec.ValidationError("That file was not found.")
    norm = os.path.normcase(real)
    for bad in sec.forbidden_roots(extra_forbidden):
        if norm == bad or norm.startswith(bad.rstrip(os.sep) + os.sep):
            raise sec.ValidationError("GrabHawk will not read files from system or program folders.")
    if max_bytes and os.path.getsize(real) > max_bytes:
        raise sec.ValidationError("That file is too large.")
    return real


def safe_stem(name):
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", os.path.splitext(os.path.basename(str(name)))[0]).strip(" .")[:80] or "file"
    return "_" + stem if stem.split(".")[0].upper() in _RESERVED else stem


def unique_path(folder, stem, tag, ext):
    p = os.path.join(folder, f"{stem}{tag}{ext}")
    n = 2
    while os.path.exists(p):
        p = os.path.join(folder, f"{stem}{tag} ({n}){ext}")
        n += 1
    return p


def probe_url_duration(url):
    """Length in seconds of a direct video link (yt-dlp gives none for plain .mp4 links). 0 if unknown."""
    ff = tool("ffprobe")
    if not ff:
        return 0
    try:
        r = subprocess.run([ff, "-v", "error", "-protocol_whitelist", "https,http,tls,tcp", "-rw_timeout", "15000000",
                            "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", url],
                           capture_output=True, text=True, timeout=40, creationflags=NOWIN)
        return max(0.0, float((r.stdout or "0").strip().splitlines()[0])) if r.returncode == 0 and r.stdout.strip() else 0
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return 0


def probe(path):
    ff = tool("ffprobe")
    if not ff:
        return {"duration": 0, "has_video": False, "has_audio": True}
    r = subprocess.run([ff, "-v", "error", "-protocol_whitelist", "file", "-print_format", "json", "-show_format",
                        "-show_streams", path], capture_output=True, text=True, timeout=60, creationflags=NOWIN)
    if r.returncode != 0:
        raise RuntimeError("Could not read this file. It may be damaged or not a media file.")
    d = json.loads(r.stdout or "{}")
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video" and s.get("disposition", {}).get("attached_pic") != 1), None)
    a = next((s for s in d.get("streams", []) if s.get("codec_type") == "audio"), None)
    try:
        dur = float(d.get("format", {}).get("duration") or (v or {}).get("duration") or (a or {}).get("duration") or 0)
    except (TypeError, ValueError):
        dur = 0
    w, h = int((v or {}).get("width") or 0), int((v or {}).get("height") or 0)
    rot = 0
    try:
        rot = int(float(((v or {}).get("tags") or {}).get("rotate") or 0))
        for sd in (v or {}).get("side_data_list") or []:
            if "rotation" in sd:
                rot = int(float(sd["rotation"]))
    except (TypeError, ValueError):
        rot = 0
    if abs(rot) % 180 == 90:  # phone videos: FFmpeg turns them upright, so width and height swap
        w, h = h, w
    return {"duration": dur, "size": int(d.get("format", {}).get("size") or 0), "has_video": v is not None, "has_audio": a is not None,
            "vcodec": (v or {}).get("codec_name", ""), "acodec": (a or {}).get("codec_name", ""), "width": w, "height": h}


def frame_jpg(src, dst, duration=0, width=360):
    """Save one still frame of a video as a small JPG (used as a thumbnail). Returns True on success."""
    ff = tool("ffmpeg")
    if not ff:
        return False
    at = max(0.0, min(float(duration or 0) * 0.15, 30.0)) if duration else 1.0
    tmp = dst + ".part.jpg"
    cmd = [ff, "-hide_banner", "-loglevel", "error", "-y", "-protocol_whitelist", "file", "-ss", f"{at:.2f}", "-i", src,
           "-frames:v", "1", "-vf", f"scale={int(width)}:-2", "-q:v", "4", tmp]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=40, creationflags=NOWIN)
        if r.returncode != 0 or not os.path.isfile(tmp) or os.path.getsize(tmp) < 200:
            if at > 0:  # very short files: try the first frame
                cmd[cmd.index("-ss") + 1] = "0"
                r = subprocess.run(cmd, capture_output=True, timeout=40, creationflags=NOWIN)
        if r.returncode == 0 and os.path.isfile(tmp) and os.path.getsize(tmp) >= 200:
            os.replace(tmp, dst)
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        os.remove(tmp)
    except OSError:
        pass
    return False


X264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"]
HW_ENCODERS = (  # tried in this order; the first one that really works on this computer is used for clips
    ("h264_nvenc", ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "21", "-b:v", "0", "-pix_fmt", "yuv420p"]),
    ("h264_qsv", ["-c:v", "h264_qsv", "-preset", "veryfast", "-global_quality", "22", "-pix_fmt", "nv12"]),
    ("h264_amf", ["-c:v", "h264_amf", "-quality", "speed", "-rc", "cqp", "-qp_i", "20", "-qp_p", "22", "-pix_fmt", "yuv420p"]),
)
_ENC = {}


def video_encoder(ff, use_hw=True):
    """Encoder arguments for clips: the graphics card's encoder (NVIDIA, Intel or AMD) when it really works, else x264.
    Each encoder is tested once with a tiny 1080x1920 encode, so a listed but broken encoder is never used."""
    if not use_hw or os.environ.get("GRABHAWK_NO_HW"):
        return list(X264)
    if ff in _ENC:
        return list(_ENC[ff])
    found = list(X264)
    try:
        listed = subprocess.run([ff, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=20, creationflags=NOWIN).stdout
        for name, args in HW_ENCODERS:
            if f" {name} " not in listed:
                continue
            r = subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=1080x1920:rate=30:duration=0.5"]
                               + args + ["-f", "null", "-"], capture_output=True, timeout=30, creationflags=NOWIN)
            if r.returncode == 0:
                found = list(args)
                break
    except (OSError, subprocess.SubprocessError):
        pass
    _ENC[ff] = found
    return list(found)


def hw_failed(ff):
    """The graphics card encoder failed on a real clip: use x264 from now on."""
    _ENC[ff] = list(X264)


# ------------------------------------------------------------------ running ffmpeg
def run_ffmpeg(cmd, duration, on_progress, cancelled, cwd=None, timeout=None):
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                         cwd=cwd, creationflags=NOWIN)
    err = []

    def drain():
        for line in p.stderr:
            err.append(line)
            if len(err) > 80:
                del err[:40]
    th = threading.Thread(target=drain, daemon=True)
    th.start()
    speed = ""
    for line in p.stdout:
        if cancelled():
            p.terminate()
            break
        k, _, v = line.strip().partition("=")
        if k == "speed":
            speed = v
        elif k in ("out_time_us", "out_time_ms") and v.isdigit() and duration:
            on_progress(min(0.99, int(v) / 1e6 / duration), speed)
    p.wait()
    th.join(timeout=2)
    if cancelled():
        raise Cancelled()
    if p.returncode != 0:
        raise RuntimeError("".join(err)[-700:] or "FFmpeg failed.")


# ------------------------------------------------------------------ converter
def clean_convert_opts(o):
    o = o if isinstance(o, dict) else {}
    fmt = str(o.get("fmt", "MP4")).upper()
    try:
        abr = int(o.get("audio_kbps", 128))
    except (TypeError, ValueError):
        abr = 128
    try:
        mb = max(0.0, min(2000.0, float(o.get("max_mb") or 0)))
    except (TypeError, ValueError):
        mb = 0.0
    return {"fmt": fmt if fmt in ALL_FMTS else "MP4", "res": o.get("res") if o.get("res") in RES else "Original",
            "quality": o.get("quality") if o.get("quality") in CRF else "Balanced",
            "speed": o.get("speed") if o.get("speed") in PRESET else "Balanced",
            "audio_kbps": abr if abr in (64, 96, 128, 192, 256, 320) else 128, "max_mb": mb,
            "no_audio": bool(o.get("no_audio")), "copy": bool(o.get("copy", True)), "same_folder": bool(o.get("same_folder", True))}


COPY_V = {"MP4": {"h264", "hevc", "mpeg4", "av1"}, "M4V": {"h264", "hevc", "mpeg4"}, "MOV": {"h264", "hevc", "mpeg4"}, "MKV": None,
          "WEBM": {"vp8", "vp9", "av1"}, "TS": {"h264", "hevc", "mpeg2video"}}
COPY_A = {"MP4": {"aac", "mp3", "ac3", "alac"}, "M4V": {"aac", "mp3", "ac3", "alac"}, "MOV": {"aac", "mp3", "alac", "ac3"}, "MKV": None,
          "WEBM": {"opus", "vorbis"}, "TS": {"aac", "mp3", "ac3", "mp2"}}


def can_copy(o, info):
    f = o["fmt"]
    if f not in COPY_V or not o["copy"] or o["res"] != "Original" or o["max_mb"] > 0 or not info.get("has_video"):
        return False
    if COPY_V[f] is not None and info.get("vcodec") not in COPY_V[f]:
        return False
    if info.get("has_audio") and not o["no_audio"] and COPY_A[f] is not None and info.get("acodec") not in COPY_A[f]:
        return False
    return True


SMALL_FOR = {"wa": 16}
PLAYS_EVERYWHERE = {"MP4": ({"h264"}, {"aac", "mp3", ""})}


def convert_options(info, path=""):
    """Look at a file and decide which conversions make sense. Every "no" comes with a reason key for the page.

    Returns {"allowed": {fmt: bool}, "why": {fmt: key}, "cards": {card: "" or key}, "recommend": card, "res": [...], "summary": key}"""
    ext = os.path.splitext(str(path))[1].lower().lstrip(".")
    v, a = bool(info.get("has_video")), bool(info.get("has_audio"))
    vc, ac = info.get("vcodec") or "", info.get("acodec") or ""
    size_mb = (info.get("size") or 0) / 1048576
    side = min(x for x in (info.get("width") or 0, info.get("height") or 0) if x) if (info.get("width") and info.get("height")) else 0
    allowed, why = {}, {}
    same_audio = {"mp3": ("MP3", "mp3"), "m4a": ("M4A", "aac"), "wav": ("WAV", "pcm_s16le"), "flac": ("FLAC", "flac"),
                  "opus": ("OPUS", "opus"), "ogg": ("OGG", "vorbis")}
    for f in VIDEO_FMTS + ("GIF",):
        allowed[f] = v
        if not v:
            why[f] = "novideo"
    for f in AUDIO_FMTS:
        allowed[f] = a
        if not a:
            why[f] = "noaudio"
    if not v and ext in same_audio and same_audio[ext][1] == ac:
        allowed[same_audio[ext][0]], why[same_audio[ext][0]] = False, "same"  # MP3 to MP3 changes nothing
    plays = v and ext in ("mp4", "m4v") and vc == "h264" and ac in ("aac", "mp3", "")
    cards = {"mp4": "" if v else "novideo", "wa": "" if v else "novideo", "mp3": "" if a else "noaudio", "gif": "" if v else "novideo", "other": ""}
    if plays and cards["mp4"] == "":
        cards["mp4"] = "plays"
    if v and size_mb and size_mb <= SMALL_FOR["wa"] * 0.97 and plays:
        cards["wa"] = "small"
    if not v and ext == "mp3" and ac == "mp3":
        cards["mp3"] = "same"
    if v and not plays:
        rec, summary = "mp4", "notplays"
    elif v and size_mb > SMALL_FOR["wa"]:
        rec, summary = "wa", "big"
    elif v:
        rec, summary = ("mp3" if a else "gif"), "plays"
    else:
        rec, summary = ("mp3" if cards["mp3"] == "" else "other"), "audio"
    res = ["Original"] + [r for r, h in RES.items() if h and (not side or h < side)]
    return {"allowed": allowed, "why": why, "cards": cards, "recommend": rec, "res": res, "summary": summary,
            "long_gif": v and (info.get("duration") or 0) > 30}


def build_convert(ff, src, out, o, info):
    fmt, dur, ab = o["fmt"], info.get("duration") or 0, f"{o['audio_kbps']}k"
    cmd = [ff, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-protocol_whitelist", "file", "-i", src, "-progress", "pipe:1", "-nostats"]
    if fmt in AUDIO_FMTS:
        cmd += ["-vn", "-map", "0:a:0"] + {"MP3": ["-c:a", "libmp3lame", "-b:a", ab], "M4A": ["-c:a", "aac", "-b:a", ab], "WAV": ["-c:a", "pcm_s16le"],
                                           "FLAC": ["-c:a", "flac"], "OPUS": ["-c:a", "libopus", "-b:a", ab], "OGG": ["-c:a", "libvorbis", "-b:a", ab],
                                           "AAC": ["-c:a", "aac", "-b:a", ab], "WMA": ["-c:a", "wmav2", "-b:a", ab], "AIFF": ["-c:a", "pcm_s16be"],
                                           "AC3": ["-c:a", "ac3", "-b:a", f"{max(192, o['audio_kbps'])}k"]}[fmt]
    elif fmt in FRAME_FMTS:   # one sharp picture from the video, a second in (or the very start of a short one)
        at = 1.0 if dur > 2 else 0.0
        cmd = [ff, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-protocol_whitelist", "file", "-ss", f"{at:.2f}", "-i", src,
               "-progress", "pipe:1", "-nostats", "-frames:v", "1", "-map", "0:v:0"]
        if RES[o["res"]]:
            cmd += ["-vf", f"scale=-2:'min({RES[o['res']]},ih)'"]
        cmd += ["-q:v", "2"] if fmt == "JPG" else []
    elif fmt == "GIF":
        h = min(RES[o["res"]] or 480, 480)
        cmd += ["-t", "30", "-an", "-vf", f"fps=12,scale=-2:'min({h},ih)':flags=lanczos,split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse", "-loop", "0"]
    else:
        cmd += ["-map", "0:v:0"] + ([] if o["no_audio"] else ["-map", "0:a:0?"]) + ["-sn", "-dn", "-map_metadata", "0"]
        if can_copy(o, info):
            cmd += ["-c", "copy"] + (["-an"] if o["no_audio"] else [])
        else:
            vbr = None
            if o["max_mb"] > 0 and dur > 0:
                a = 0 if o["no_audio"] else min(o["audio_kbps"], 128)
                vbr = max(80, int(o["max_mb"] * 8 * 1024 * 0.94 / dur - a))
            q = o["quality"]
            if fmt in ("MP4", "MKV", "MOV", "M4V", "TS", "FLV", "3GP"):
                cmd += ["-c:v", "libx264", "-preset", PRESET[o["speed"]], "-pix_fmt", "yuv420p"]
                cmd += ["-b:v", f"{vbr}k", "-maxrate", f"{int(vbr * 1.5)}k", "-bufsize", f"{vbr * 2}k"] if vbr else ["-crf", str(CRF[q])]
            elif fmt == "WEBM":
                cmd += ["-c:v", "libvpx-vp9", "-row-mt", "1", "-deadline", "good", "-cpu-used", "4", "-pix_fmt", "yuv420p"]
                cmd += ["-b:v", f"{vbr}k"] if vbr else ["-b:v", "0", "-crf", str(VP9[q])]
            elif fmt == "AVI":
                cmd += ["-c:v", "mpeg4", "-vtag", "xvid"] + (["-b:v", f"{vbr}k"] if vbr else ["-q:v", str(MPEG4Q[q])])
            else:  # WMV
                cmd += ["-c:v", "wmv2", "-b:v", f"{vbr}k" if vbr else {"High": "4M", "Balanced": "2M", "Small": "1M"}[q]]
            if RES[o["res"]]:
                cmd += ["-vf", f"scale=-2:'min({RES[o['res']]},ih)'"]
            elif (info.get("width") or 0) % 2 or (info.get("height") or 0) % 2:   # H.264 needs even sizes (some GIFs and phone videos)
                cmd += ["-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2"]
            if o["no_audio"]:
                cmd += ["-an"]
            else:
                cmd += ["-c:a", {"MP4": "aac", "MKV": "aac", "MOV": "aac", "M4V": "aac", "TS": "aac", "FLV": "aac", "3GP": "aac",
                                 "WEBM": "libopus", "AVI": "libmp3lame", "WMV": "wmav2"}[fmt], "-b:a", ab]
        if fmt in ("MP4", "MOV", "M4V"):
            cmd += ["-movflags", "+faststart"]
    return cmd + [out]


# ------------------------------------------------------------------ captions: text model
_TXT = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def clean_caption_text(s):
    s = _TXT.sub("", str(s or "")).replace("-->", "->").replace("\r", " ").replace("\n", " ")
    s = s.replace("{", "(").replace("}", ")").replace("\\", "")  # no markup or override tags can survive in any caption file
    return re.sub(r"\s+", " ", s).strip()[:500]


def words_from_text(text, start, end):
    toks = text.split()
    if not toks:
        return []
    weights = [max(1, len(t)) for t in toks]
    total, t, out = sum(weights), start, []
    span = max(0.2, end - start)
    for tok, w in zip(toks, weights):
        d = span * w / total
        out.append({"w": tok, "s": round(t, 3), "e": round(t + d, 3)})
        t += d
    return out


def make_chunks(words, max_words=7, max_chars=42, max_dur=5.0, gap=0.7):
    chunks, cur = [], []

    def flush():
        if cur:
            s = cur[0]["s"]
            chunks.append({"start": s, "end": max(cur[-1]["e"], s + 0.3), "text": " ".join(x["w"] for x in cur), "words": list(cur)})
            cur.clear()
    for w in words:
        if cur and (len(cur) >= max_words or len(" ".join(x["w"] for x in cur)) + 1 + len(w["w"]) > max_chars
                    or w["e"] - cur[0]["s"] > max_dur or w["s"] - cur[-1]["e"] > gap
                    or (len(cur) >= 2 and re.search(r"[.!?…۔]$", cur[-1]["w"]))):
            flush()
        cur.append(w)
    flush()
    for a, b in zip(chunks, chunks[1:]):
        a["end"] = round(min(a["end"], max(a["start"] + 0.1, b["start"] - 0.01)), 3)
    return chunks


def normalize_segments(segs, limit=5000):
    out = []
    for s in (segs if isinstance(segs, list) else [])[:limit]:
        try:
            a, b = float(s["start"]), float(s["end"])
        except (KeyError, TypeError, ValueError):
            continue
        text = clean_caption_text(s.get("text"))
        if not text or not (0 <= a < b < 1e6):
            continue
        words = []
        for w in (s.get("words") if isinstance(s.get("words"), list) else [])[:200]:
            try:
                words.append({"w": clean_caption_text(w["w"]), "s": float(w["s"]), "e": float(w["e"])})
            except (KeyError, TypeError, ValueError):
                words = []
                break
        if not words or " ".join(w["w"] for w in words) != text:
            words = words_from_text(text, a, b)
        out.append({"start": round(a, 3), "end": round(b, 3), "text": text, "words": words})
    return out


def ts(t, sep):
    t = max(0.0, float(t))
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}{sep}{ms % 1000:03d}"


def wrap(text, width=42):
    if len(text) <= width or " " not in text:
        return text
    mid = len(text) // 2
    cut = min((i for i, c in enumerate(text) if c == " "), key=lambda i: abs(i - mid))
    return text[:cut] + "\n" + text[cut + 1:]


def to_srt(segs):
    return "".join(f"{i}\n{ts(s['start'], ',')} --> {ts(s['end'], ',')}\n{wrap(s['text'])}\n\n" for i, s in enumerate(segs, 1))


def to_vtt(segs):
    return "WEBVTT\n\n" + "".join(f"{ts(s['start'], '.')} --> {ts(s['end'], '.')}\n{wrap(s['text'])}\n\n" for s in segs)


def to_txt(segs):
    return "\n".join(s["text"] for s in segs) + "\n"


_CUE = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{3})\s*-->\s*(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{3})")


def parse_subs(text):
    segs, lines, i = [], text.replace("\r", "").splitlines(), 0
    while i < len(lines):
        m = _CUE.search(lines[i])
        i += 1
        if not m:
            continue
        g = m.groups()
        a = int(g[0] or 0) * 3600 + int(g[1]) * 60 + int(g[2]) + int(g[3]) / 1000
        b = int(g[4] or 0) * 3600 + int(g[5]) * 60 + int(g[6]) + int(g[7]) / 1000
        buf = []
        while i < len(lines) and lines[i].strip():
            buf.append(re.sub(r"<[^>]+>", "", lines[i]))
            i += 1
        if buf:
            segs.append({"start": a, "end": b, "text": " ".join(buf)})
    return normalize_segments(segs)


# ------------------------------------------------------------------ captions: animated ASS
def clean_style(o):
    o = o if isinstance(o, dict) else {}

    def col(k, d):
        return o.get(k) if isinstance(o.get(k), str) and HEX.match(o.get(k)) else d
    try:
        size = max(3.0, min(12.0, float(o.get("size", 6))))
    except (TypeError, ValueError):
        size = 6.0
    return {"style": o.get("style") if o.get("style") in STYLES else "highlight", "font": o.get("font") if o.get("font") in FONTS else "Arial",
            "size": size, "pos": o.get("pos") if o.get("pos") in POSITIONS else "bottom",
            "color": col("color", "#FFFFFF"), "hl": col("hl", "#FFD400"), "outline": col("outline", "#000000"),
            "upper": bool(o.get("upper")), "bold": bool(o.get("bold", True)),
            "kw": o.get("kw") if isinstance(o.get("kw"), str) and HEX.match(o.get("kw")) else ""}  # colour for key words, "" = off


def _bgr(hexs):
    return f"{hexs[5:7]}{hexs[3:5]}{hexs[1:3]}".upper()


def _t(t):
    cs = int(round(max(0.0, t) * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _x(s, upper):
    s = clean_caption_text(s).replace("\\", "").replace("{", "(").replace("}", ")")
    return s.upper() if upper else s


def build_ass(segs, st, W, H, shift=0.0, anim=True):
    st = clean_style(st)
    size = max(16, int(H * st["size"] / 100))
    outline = max(2, round(size * 0.07))
    align = {"bottom": 2, "low": 2, "middle": 5, "top": 8}[st["pos"]]
    mv, mx = int(H * (0.24 if st["pos"] == "low" else 0.07)), int(W * 0.06)  # "low" sits above the Shorts/Reels buttons
    kar = st["style"] == "karaoke"
    prim, sec_ = (_bgr(st["hl"]), _bgr(st["color"])) if kar else (_bgr(st["color"]), _bgr(st["hl"]))
    out = [f"[Script Info]\nScriptType: v4.00+\nPlayResX: {W}\nPlayResY: {H}\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
           "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, "
           "StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
           f"Style: Default,{st['font']},{size},&H00{prim},&H00{sec_},&H00{_bgr(st['outline'])},&H80000000,{-1 if st['bold'] else 0},0,0,0,100,100,0,0,1,"
           f"{outline},0,{align},{mx},{mx},{mv},1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"]

    def ev(a, b, text):
        a, b = a - shift, b - shift
        if b > 0 and b > a:
            out.append(f"Dialogue: 0,{_t(a)},{_t(b)},Default,,0,0,0,,{text}\n")
    hl = f"\\1c&H{_bgr(st['hl'])}&"
    kw = f"\\1c&H{_bgr(st['kw'])}&" if st["kw"] else ""

    def kx(x, up):  # a key word keeps its own colour
        t = _x(x["w"], up)
        return f"{{{kw}}}{t}{{\\r}}" if (kw and x.get("k")) else t
    for s in segs:
        words, up = s["words"], st["upper"]
        if st["style"] == "classic":
            line = wrap(_x(s["text"], up), 32).replace("\n", "\\N")
            if kw and words:
                line = " ".join(kx(x, up) for x in words)
            ev(s["start"], s["end"], line)
        elif st["style"] == "karaoke":
            parts = []
            for i, w in enumerate(words):
                nxt = words[i + 1]["s"] if i + 1 < len(words) else s["end"]
                parts.append(f"{{\\kf{max(1, int(round((nxt - w['s']) * 100)))}}}{_x(w['w'], up)}")
            ev(s["start"], s["end"], " ".join(parts))
        elif st["style"] == "highlight":
            for i, w in enumerate(words):
                nxt = words[i + 1]["s"] if i + 1 < len(words) else s["end"]
                txt = " ".join((f"{{{hl}\\fscx112\\fscy112}}{_x(x['w'], up)}{{\\r}}" if j == i else kx(x, up)) for j, x in enumerate(words))
                ev(w["s"], nxt, txt)
        else:  # pop: one word at a time with a small pop-in
            for i, w in enumerate(words):
                nxt = words[i + 1]["s"] if i + 1 < len(words) else s["end"]
                ev(w["s"], nxt, (f"{{\\fscx65\\fscy65\\t(0,110,\\fscx100\\fscy100)}}" if anim else "") + (f"{{{kw}}}" if (kw and w.get("k")) else "") + _x(w["w"], up))
    return "".join(out)


def _with_ass(src_info, segs, style, shift, fn, anim=True):
    W, H = src_info.get("width") or 1280, src_info.get("height") or 720
    tmp = tempfile.mkdtemp(prefix="grabhawk_")
    try:
        with open(os.path.join(tmp, "subs.ass"), "w", encoding="utf-8") as f:
            f.write(build_ass(segs, style, W, H, shift, anim))
        return fn(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def preview_png(ff, src, info, seg, style, t):
    def go(tmp):
        pre = ["-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
        if info.get("has_video"):
            cmd = [ff] + pre + ["-protocol_whitelist", "file", "-ss", f"{max(0.0, t):.3f}", "-i", src]
        else:
            cmd = [ff] + pre + ["-f", "lavfi", "-i", "color=c=0x101418:s=1280x720"]
        cmd += ["-frames:v", "1", "-vf", "ass=subs.ass,scale=720:-2", "preview.png"]
        r = subprocess.run(cmd, cwd=tmp, capture_output=True, text=True, timeout=60, creationflags=NOWIN)
        if r.returncode != 0:
            msg = (r.stderr or "")[-400:]
            raise RuntimeError("Your FFmpeg does not include the caption renderer (libass). Reinstall it with: winget install Gyan.FFmpeg"
                               if "No such filter" in msg else msg or "Preview failed.")
        with open(os.path.join(tmp, "preview.png"), "rb") as f:
            return f.read()
    return "data:image/png;base64," + base64.b64encode(_with_ass({**info, "width": info.get("width") or 1280, "height": info.get("height") or 720},
                                                                  [seg], style, t, go, anim=False)).decode()


def burn(ff, src, out, info, segs, style, o, on_progress, cancelled):
    def go(tmp):
        acopy = info.get("acodec") in ("aac", "mp3") and o["fmt"] in ("MP4", "MOV", "MKV")
        cmd = [ff, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-protocol_whitelist", "file", "-i", src, "-progress", "pipe:1", "-nostats",
               "-vf", "ass=subs.ass", "-c:v", "libx264", "-preset", PRESET[o["speed"]], "-crf", str(CRF[o["quality"]]), "-pix_fmt", "yuv420p"]
        cmd += ["-c:a", "copy"] if acopy else ["-c:a", "aac", "-b:a", "160k"]
        cmd += (["-movflags", "+faststart"] if o["fmt"] in ("MP4", "MOV") else []) + [out]
        try:
            run_ffmpeg(cmd, info.get("duration") or 0, on_progress, cancelled, cwd=tmp)
        except RuntimeError as e:
            if "No such filter" in str(e):
                raise RuntimeError("Your FFmpeg does not include the caption renderer (libass). Reinstall it with: winget install Gyan.FFmpeg")
            raise
    _with_ass(info, segs, style, 0.0, go)


def clean_words(words, limit=20000):
    """Validate a list of timed words {"w","s","e"} that came from the page or a saved file."""
    out = []
    for w in (words if isinstance(words, list) else [])[:limit]:
        if not isinstance(w, dict):
            continue
        try:
            s, e = float(w.get("s")), float(w.get("e"))
        except (TypeError, ValueError):
            continue
        txt = clean_caption_text(w.get("w"))[:60]
        if txt and 0 <= s <= 1e6 and s <= e <= s + 30:
            out.append({"w": txt, "s": round(s, 3), "e": round(e, 3), **({"k": True} if w.get("k") is True else {})})
    out.sort(key=lambda x: x["s"])
    return out


def loudness(ff, src, duration, cancelled, step=0.5):
    """Loudness in dB for every `step` seconds (used to find lively moments). Returns [] if it cannot be measured."""
    rate = 8000
    cmd = [ff, "-nostdin", "-hide_banner", "-loglevel", "error", "-protocol_whitelist", "file", "-i", src, "-vn", "-map", "0:a:0",
           "-ac", "1", "-af", f"aresample={rate},asetnsamples=n={int(rate * step)}:p=0,astats=metadata=1:reset=1,"
           "ametadata=mode=print:key=lavfi.astats.Overall.RMS_level:file=-", "-f", "null", "-"]
    out = []
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                             creationflags=NOWIN)
        for line in p.stdout:
            if cancelled():
                p.terminate()
                raise Cancelled()
            if "RMS_level=" in line:
                v = line.split("=", 1)[1].strip()
                try:
                    out.append(max(-90.0, float(v)))
                except ValueError:
                    out.append(-90.0)  # "-inf" for digital silence
        p.wait(timeout=600)
    except Cancelled:
        raise
    except Exception:
        return []
    return out[:int((duration or 1e6) / step) + 10]


# ------------------------------------------------------------------ speech to text
MODEL_MB = {"tiny": 75, "base": 145, "small": 485}
MODEL_REV = {  # exact commits of Systran/faster-whisper-* (checked Nov 2026; unchanged since 2023), so a changed repo is never pulled
    "tiny": "d90ca5fe260221311c53c58e660288d3deb8d356",
    "base": "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66",
    "small": "536b0662742c02347bc0e980a01041f333bce120",
}
MODEL_FILES = ("config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*")


def model_path(model_dir, model):
    """Each speech model lives in its own plain folder (no Hugging Face cache, no symlinks, so Windows is happy)."""
    return os.path.join(model_dir, "fw-" + model)


def _model_ok(p):
    try:
        names = set(os.listdir(p))
        return (os.path.getsize(os.path.join(p, "model.bin")) > 1_000_000 and "config.json" in names and "tokenizer.json" in names
                and any(n.startswith("vocabulary.") for n in names))
    except OSError:
        return False


def _old_cache(model_dir, model):
    """A model downloaded by an older GrabHawk (Hugging Face cache layout)."""
    snap = os.path.join(model_dir, f"models--Systran--faster-whisper-{model}", "snapshots")
    try:
        for d in sorted(os.listdir(snap)):
            if _model_ok(os.path.join(snap, d)):
                return os.path.join(snap, d)
    except OSError:
        pass
    return ""


def model_ready(model_dir, model):
    return _model_ok(model_path(model_dir, model)) or bool(_old_cache(model_dir, model))


def _fw_installed():
    import importlib.util as iu
    try:
        return iu.find_spec("faster_whisper") is not None
    except (ImportError, ValueError):
        return False


def engine_status(model_dir):
    """The speech engine is sherpa-onnx (Parakeet for English, Whisper for other languages); faster-whisper is the old fallback."""
    if og_speech.available():
        return {"installed": True, "engine": "sherpa", "models": og_speech.status(model_dir)}
    return {"installed": _fw_installed(), "engine": "faster-whisper",
            "models": {m: model_ready(model_dir, m) for m in MODELS}}


def speech_folder(model_dir, model):
    return og_speech.folder(model_dir, model) if og_speech.available() else model_path(model_dir, model)


def _dir_mb(p):
    total = 0
    for root, _d, files in os.walk(p):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total / 1e6


def speech_error_kind(ex):
    """Turns a download or load failure into one of: engine, offline, blocked, disk, broken."""
    low = (type(ex).__name__ + " " + str(ex)).lower()
    if "speech_deep_folder" in low:
        return "deep"
    if any(k in low for k in ("dll load failed", "winerror 126", "winerror 127", "winerror 1114", "specified module could not be found",
                              "specified procedure could not be found", "initialization routine failed", "vcruntime", "msvcp", "vcomp")):
        return "runtime"
    if "speech_engine_missing" in low or "no module named" in low:
        return "engine"
    if "no space" in low or "errno 28" in low or "disk full" in low:
        return "disk"
    if any(k in low for k in ("getaddrinfo", "name or service not known", "nodename nor servname", "failed to resolve", "temporary failure in name",
                              "network is unreachable", "no route to host", "offline", "localentrynotfound", "cannot find the requested files")):
        return "offline"
    if any(k in low for k in ("timed out", "timeout", "connection", "ssl", "certificate", "403", "forbidden", "max retries", "proxy", "reset by peer")):
        return "blocked"
    return "broken"


_MODEL_LOCK = threading.Lock()


def ensure_model(model, model_dir, on_status=None, cancelled=None):
    """Returns the folder of a ready speech model, downloading it the first time.
    Tries the normal download, then without the Xet protocol, then the hf-mirror.com mirror. Partial downloads resume.
    Raises RuntimeError("SPEECH_MODEL_FAILED:<kind>: <detail>") when every try fails."""
    if og_speech.available():
        key = model if model in og_speech.SPEC else "base"
        try:
            return og_speech.ensure(model_dir, key, on_status, cancelled)
        except og_speech.Cancelled:
            raise Cancelled()
    model = model if model in MODELS else "base"
    with _MODEL_LOCK:
        p = model_path(model_dir, model)
        if _model_ok(p):
            return p
        old = _old_cache(model_dir, model)
        if old:
            return old
        try:
            import huggingface_hub as hub
            from huggingface_hub import constants as hc
        except ImportError as ex:
            raise RuntimeError("SPEECH_MODEL_FAILED:engine: " + str(ex)[:160])
        os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
        os.makedirs(p, exist_ok=True)
        size = MODEL_MB.get(model, 150)
        stop = threading.Event()

        def watch():
            while not stop.wait(1.0):
                if on_status:
                    on_status(f"Downloading the speech model, one time only: {min(size, int(_dir_mb(p)))} of about {size} MB")
        threading.Thread(target=watch, daemon=True).start()
        tries = [("normal", None, False), ("no-xet", None, True), ("mirror", "https://hf-mirror.com", True)]
        errors, last = [], None
        try:
            for name, endpoint, no_xet in tries:
                if cancelled and cancelled():
                    raise Cancelled()
                old_xet = getattr(hc, "HF_HUB_DISABLE_XET", False)
                try:
                    if no_xet and hasattr(hc, "HF_HUB_DISABLE_XET"):
                        hc.HF_HUB_DISABLE_XET = True
                    extra = {"endpoint": endpoint} if endpoint else {}
                    try:
                        hub.snapshot_download(repo_id=f"Systran/faster-whisper-{model}", revision=MODEL_REV[model], local_dir=p,
                                              allow_patterns=list(MODEL_FILES), etag_timeout=20, **extra)
                    except TypeError:  # very old huggingface_hub without some options
                        if endpoint:
                            continue
                        hub.snapshot_download(repo_id=f"Systran/faster-whisper-{model}", revision=MODEL_REV[model], local_dir=p,
                                              allow_patterns=list(MODEL_FILES))
                    if _model_ok(p):
                        return p
                    errors.append(f"{name}: files missing after download")
                except Cancelled:
                    raise
                except Exception as ex:
                    last = ex
                    errors.append(f"{name}: {type(ex).__name__}: {str(ex)[:140]}")
                finally:
                    if hasattr(hc, "HF_HUB_DISABLE_XET"):
                        hc.HF_HUB_DISABLE_XET = old_xet
        finally:
            stop.set()
        kind = speech_error_kind(last) if last else "broken"
        raise RuntimeError(f"SPEECH_MODEL_FAILED:{kind}: " + " | ".join(errors)[:600])


def _load_model(model, model_dir, on_status, cancelled):
    from faster_whisper import WhisperModel
    p = ensure_model(model, model_dir, on_status, cancelled)
    if on_status:
        on_status("Loading the speech model")
    threads = max(1, min(8, (os.cpu_count() or 4)))
    tries = [("int8", threads), ("int8", 0), ("float32", 0)]  # some CPUs or builds refuse one of these
    errors = []
    for fresh in (False, True):
        if fresh:
            if p != model_path(model_dir, model) or speech_error_kind(errors[-1][1]) == "runtime":
                break
            shutil.rmtree(p, ignore_errors=True)  # a broken or half-written model: download it once more
            p = ensure_model(model, model_dir, on_status, cancelled)
        for ct, th in tries:
            try:
                return WhisperModel(p, device="cpu", compute_type=ct, cpu_threads=th)
            except Exception as ex:
                errors.append((f"{ct}/{th}", ex))
    raise RuntimeError("SPEECH_LOAD_FAILED: " + " | ".join(f"{k}: {type(e).__name__}: {str(e)[:200]}" for k, e in errors))


def extract_audio(ff, src, wav, duration, on_progress, cancelled):
    run_ffmpeg([ff, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-protocol_whitelist", "file", "-i", src, "-vn", "-map", "0:a:0",
                "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-progress", "pipe:1", "-nostats", wav], duration, on_progress, cancelled)


def transcribe(wav, language, task, model, prompt, on_progress, cancelled, model_dir, on_status, fast=False, roman=False):
    """Words [{'w','s','e'}...] and the spoken language. roman=True writes Hindi/Urdu captions in Roman letters (for clips)."""
    if TRANSCRIBER:
        words, lang = TRANSCRIBER(wav, language, task, model, prompt, on_progress, cancelled)
    elif og_speech.available():
        words, lang = _sherpa(wav, language, task, model, on_progress, cancelled, model_dir, on_status)
    else:
        words, lang = _faster_whisper(wav, language, task, model, prompt, on_progress, cancelled, model_dir, on_status, fast)
    if roman:
        from subtitles import roman as og_roman
        words = og_roman.words(words)
    return words, lang


def _sherpa(wav, language, task, model, on_progress, cancelled, model_dir, on_status):
    try:
        return og_speech.transcribe(wav, language, task, model, model_dir, on_progress, on_status, cancelled)
    except og_speech.Cancelled:
        raise Cancelled()
    except RuntimeError as ex:
        if str(ex).startswith("SPEECH_"):
            raise
        raise RuntimeError(f"SPEECH_LISTEN_FAILED: {type(ex).__name__}: {str(ex)[:400]}")
    except Exception as ex:  # noqa: BLE001 - reported to the person with its details
        if speech_error_kind(ex) == "runtime":
            raise RuntimeError(f"SPEECH_LOAD_FAILED: {type(ex).__name__}: {str(ex)[:400]}")
        raise RuntimeError(f"SPEECH_LISTEN_FAILED: {type(ex).__name__}: {str(ex)[:400]}")


def _faster_whisper(wav, language, task, model, prompt, on_progress, cancelled, model_dir, on_status, fast):
    try:
        import faster_whisper  # noqa: F401
    except Exception:
        raise RuntimeError("SPEECH_ENGINE_MISSING")
    m = _load_model(model, model_dir, on_status, cancelled)
    on_status("Listening to the audio")
    first = None
    for vad in (True, False):  # the silence finder (onnxruntime) fails on some PCs: then listen without it
        try:
            segs, info = m.transcribe(wav, language=None if language == "auto" else language, task=task, word_timestamps=True, vad_filter=vad,
                                      beam_size=1 if fast else 5, initial_prompt=prompt or None)
            words, dur = [], info.duration or 1
            for seg in segs:
                if cancelled():
                    raise Cancelled()
                ws = [w for w in (seg.words or []) if w.word.strip()]
                words += ([{"w": w.word.strip(), "s": round(w.start, 3), "e": round(w.end, 3)} for w in ws] if ws
                          else words_from_text(seg.text.strip(), seg.start, seg.end))
                on_progress(min(0.99, seg.end / dur), "")
            return words, info.language
        except Cancelled:
            raise
        except Exception as ex:
            if first is None:
                first = ex
            if not vad:
                raise RuntimeError(f"SPEECH_LISTEN_FAILED: {type(first).__name__}: {str(first)[:300]} | without VAD: {type(ex).__name__}: {str(ex)[:300]}")
