"""Clips chosen by hand: the person watches the video, marks the parts, and each part becomes a finished clip.

The page gets three things for a video: a file it can play, its loudness for the timeline, and the lines spoken in it
when they are already known. Only the chosen parts are transcribed, so this is quick even for a very long video."""
import array
import json
import math
import subprocess
import threading
from pathlib import Path

import numpy as np

from . import brain, config, ctx, jobs, media, roman, safe, transcribe

MAX_CLIPS = 10               # made from one video in one go
PLAYS = {"h264", "vp8", "vp9", "av1"}
BOXES = {".mp4", ".m4v", ".mov", ".webm"}
_making: dict = {}           # video id -> {"state", "msg"}
_lock = threading.Lock()
_words_lock = threading.Lock()


def _codec(path) -> str:
    out = media.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name", "-of", "default=nw=1:nk=1", str(path)])
    return (out or "").strip().splitlines()[0].strip() if (out or "").strip() else ""


def _wave(src: Path, out: Path):
    """One byte of loudness for every 50 ms."""
    p = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-i", str(src), "-vn", "-ac", "1", "-af", "aresample=async=1:first_pts=0", "-ar", "4000", "-t", str(int(config.MAX_VIDEO_HOURS * 3600) + 60), "-f", "s16le", "-"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    buf, rest = bytearray(), b""
    while True:
        b = p.stdout.read(400 * 512)
        if not b:
            break
        b = rest + b
        n = len(b) // 400 * 400
        rest = b[n:]
        if n:
            a = np.abs(np.frombuffer(b[:n], dtype="<i2").astype(np.int32)).reshape(-1, 200).max(axis=1)
            buf += array.array("B", np.minimum(255, (a / 32768) ** 0.6 * 255).astype(np.uint8).tobytes()).tobytes()
    p.wait()
    out.write_bytes(bytes(buf))


def source(job):
    p = job.get("source_path")
    return Path(p) if p and Path(p).is_file() else None


def play_file(job):
    """The file the page plays: the video itself, or a small copy when a browser cannot play it."""
    copy = Path(job["dir"]) / "preview.mp4"
    return copy if copy.is_file() else source(job)


def prepare(job, stage=lambda s, p: None):
    """Everything the page needs before parts can be chosen."""
    d = Path(job["dir"])
    src = source(job)
    if not src:
        if job["source"]["type"] != "url":
            raise RuntimeError("The video file is not here any more. Add the video again.")
        stage("Getting the video", 0.1)
        src = media.download(job["source"]["url"], d, int(job["options"].get("quality") or 720))
    if not job.get("width") or not job.get("source_path"):
        info = media.probe(src, silent_ok=True)
        job.update(silent=info["silent"], source_path=str(src), width=info["width"], height=info["height"], duration=info["duration"])
    if not (d / "wave.bin").is_file():
        stage("Reading the sound", 0.75)
        _wave(src, d / "wave.bin")
    if not (d / "preview.mp4").is_file() and not (src.suffix.lower() in BOXES and _codec(src) in PLAYS):
        stage("Making a copy that plays here", 0.85)
        tmp = d / "preview.part.mp4"
        media.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(src), "-map", "0:v:0", "-map", "0:a:0?", "-vf", "scale=-2:'min(480,ih)'", "-c:v", "libx264", "-preset", "ultrafast",
                   "-crf", "27", "-g", "30", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-ac", "2", "-movflags", "+faststart", str(tmp)], timeout=6 * 3600)
        tmp.replace(d / "preview.mp4")
    if not (d / "words.json").is_file():
        (d / "words.json").write_text("[]", encoding="utf-8")
    jobs.save(job)


def status(job) -> dict:
    """Is the video ready to pick from? Starts getting it ready when it is not."""
    d = Path(job["dir"])
    src = source(job)
    ready = src and (d / "wave.bin").is_file() and ((d / "preview.mp4").is_file() or (src.suffix.lower() in BOXES and job.get("plays") is not False))
    jid = job["id"]
    if ready:
        with _lock:
            _making.pop(jid, None)
        return {"state": "ready", "duration": job.get("duration") or 0, "lines": lines(job), "title": job.get("title") or ""}
    with _lock:
        now = _making.get(jid)
        if now and now["state"] == "error":
            _making.pop(jid)
            return dict(now)
        if now:
            return dict(now)
        _making[jid] = {"state": "busy", "msg": "Getting ready"}

    def work():
        try:
            prepare(job, lambda s, p: _making[jid].update(msg=s))
            job["plays"] = True
            with _lock:
                _making.pop(jid, None)
        except Exception as e:  # noqa: BLE001 - shown to the person, who can try again
            with _lock:
                _making[jid] = {"state": "error", "msg": safe.friendly(e, 250)}
    threading.Thread(target=ctx.bind(work), daemon=True).start()
    return {"state": "busy", "msg": "Getting ready"}


def lines(job) -> list:
    """What is said, in short lines, when the video was already listened to."""
    try:
        words = json.loads((Path(job["dir"]) / "words.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for w in words:
        if out and w["s"] - out[-1]["e"] < 0.9 and len(out[-1]["t"]) < 70 and not out[-1]["t"].endswith((".", "?", "!")):
            out[-1]["e"], out[-1]["t"] = w["e"], out[-1]["t"] + " " + w["w"]
        else:
            out.append({"s": w["s"], "e": w["e"], "t": w["w"]})
    return [{**x, "t": roman.to_roman(x["t"])} for x in out[:6000]]


def add(job, parts, style=None, layout=None, captions=None, tight=None) -> int:
    """Queue one clip for every chosen part. Raises ValueError with a sentence the person can act on."""
    if not isinstance(parts, list) or not parts:
        raise ValueError("Choose at least one part of the video.")
    if len(parts) > MAX_CLIPS:
        raise ValueError(f"Up to {MAX_CLIPS} clips can be made from one video at a time.")
    if not source(job):
        raise ValueError("The video file is not here any more. Add the video again.")
    dur, ready = job.get("duration") or 0, []
    for p in parts:
        try:
            a, b = float(p["start"]), float(p["end"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("Those times aren't valid.")
        if not (math.isfinite(a) and math.isfinite(b)) or a < 0:
            raise ValueError("Those times aren't valid.")
        b = min(b, dur) if dur else b
        if not 3 <= b - a <= 180.05:
            raise ValueError("A clip can be 3 to 180 seconds long.")
        ready.append((round(a, 2), round(b, 2), brain._text(p.get("title"), 100)))
    o = job["options"]
    look = jobs.clean_options({k: v for k, v in (("style", style), ("layout", layout), ("captions", captions), ("tight", tight)) if v is not None})
    used = [int("".join(ch for ch in c["id"] if ch.isdigit()) or 0) for c in job["clips"]]
    n = max(used, default=0)
    made = []
    for a, b, title in sorted(ready):
        n += 1
        made.append({"id": f"clip{n:02d}", "start": a, "end": b, "score": 0, "category": "other", "hook": "", "title": title, "description": "", "hashtags": [], "highlight_words": [],
                     "reason": "Clipped by hand.", "parts": {}, "style": look.get("style", o["style"]), "layout": look.get("layout", o["layout"]),
                     "captions": look.get("captions", o.get("captions", True)), "tight": look.get("tight", o.get("tight", False)), "status": "queued", "version": 0, "hand": True})
    with jobs._lock:
        job["clips"] += made
    job["stage"] = "Done"
    jobs.save(job)
    for c in made:
        jobs._q.put(("clip", job["id"], c["id"]))
    return len(made)


def words_for(job, clip, words) -> list:
    """The words of a hand-picked part: the known ones, or this part is listened to now. The AI then writes its title."""
    if job.get("silent"):
        return []
    a, b = clip["start"], clip["end"]
    f = Path(job["dir"]) / "words.json"
    asked = [x for x in job.get("heard", []) if x[0] <= a + 0.5 and x[1] >= b - 0.5]
    inside = [w for w in words if a <= w["s"] <= b]
    known = asked or (job.get("done_blocks") and inside and inside[0]["s"] - a < 12 and b - inside[-1]["e"] < 12)
    if not known:
        lo = max(0.0, a - 1.5)
        wav = Path(job["dir"]) / f"{clip['id']}.hand.wav"
        media.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-ss", f"{lo:.2f}", "-t", f"{b - lo + 1.5:.2f}", "-i", str(source(job)), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)])
        try:
            sound = media.load_audio(wav)
            if not job.get("lang"):
                job["lang"] = transcribe.language(sound)
            if transcribe.english(job["lang"]) and not transcribe.model_ready() and not transcribe.REMOTE:
                from . import fetch_model
                fetch_model.ensure()
            heard = [dict(w, s=round(w["s"] + lo, 2), e=round(w["e"] + lo, 2)) for w in transcribe.transcribe(sound, lang=job["lang"])]
        finally:
            wav.unlink(missing_ok=True)
        with _words_lock:
            try:
                old = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                old = []
            words = sorted([w for w in old if not lo <= w["s"] < b + 1.5] + heard, key=lambda w: w["s"])
            f.write_text(json.dumps(words), encoding="utf-8")
            job.setdefault("heard", []).append([lo, b + 1.5])
    if not clip.get("described"):
        clip["described"] = True
        text = " ".join(w["w"] for w in words if a <= w["s"] <= b)
        d = brain.describe(text, job.get("title") or "", job.get("uploader") or "", game=job.get("game") or None)
        for k in ("hook", "description", "hashtags", "highlight_words", "category"):
            if d.get(k) and not clip.get(k):
                clip[k] = d[k]
        if d.get("title") and not clip["title"]:
            clip["title"] = d["title"]
        clip["title"] = clip["title"] or (job.get("title") or "Clip")[:100]
    return words
