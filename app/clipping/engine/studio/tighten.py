"""Cuts the dead air out of a clip: pauses where nothing is heard, and "um" and "uh". The clip gets shorter and quicker.

Only real silence goes: music, a game, laughter or applause between two sentences is sound, so it stays. A copy of the clip
without those parts is made first; everything after it (following the speaker, captions, the title) works on that copy."""
import re
import subprocess
from pathlib import Path

import numpy as np

from .media import NO_WINDOW

RATE, HOP = 8000, 160                    # looked at in steps of 20 ms
PAUSE, KEEP = 0.62, 0.14                 # a pause this long is cut, and this much of it is left on each side
FILLER = re.compile(r"^(?:u+h*m+|u+h+|e+r+m*|a+h+m+|h+m+|mm+)[,.…]*$", re.I)


def _sound(src, start, dur):
    p = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(src), "-vn", "-ac", "1", "-af", "aresample=async=1:first_pts=0", "-ar", str(RATE),
                        "-f", "s16le", "-"], capture_output=True, timeout=180, creationflags=NO_WINDOW)
    a = np.frombuffer(p.stdout, np.int16).astype(np.float32) / 32768
    n = len(a) // HOP
    return np.sqrt((a[:n * HOP].reshape(n, HOP) ** 2).mean(axis=1) + 1e-12)


def keep(rms, dur, words, exact=True):
    """The parts that stay: [(from, to)] in seconds of the clip. words: times inside the clip."""
    if len(rms) < 50:
        return [(0.0, dur)]
    loud = float(np.percentile(rms, 85))
    if loud < 0.004:
        return [(0.0, dur)]
    quiet = rms < max(0.0012, min(loud * 0.07, float(np.percentile(rms, 4)) * 2.2 + 0.0006))
    step, cuts, i = HOP / RATE, [], 0
    while i < len(quiet):
        if quiet[i]:
            j = i
            while j < len(quiet) and quiet[j]:
                j += 1
            if (j - i) * step >= PAUSE:
                cuts.append((i * step + KEEP, j * step - KEEP))
            i = j
        else:
            i += 1
    if exact:                             # "um" and "uh", when the times of the words are exact
        for k, w in enumerate(words):
            if FILLER.match(w["w"]) and 0.5 < w["s"] < dur - 1:
                end = words[k + 1]["s"] - 0.03 if k + 1 < len(words) else w["e"]
                if 0.1 < end - w["s"] < 1.6:
                    cuts.append((w["s"] - 0.02, end))
    cuts = sorted((max(0.0, a), min(dur, b)) for a, b in cuts if b - a > 0.08)
    out, at = [], 0.0
    for a, b in cuts:
        if a > at + 0.12:
            out.append((round(at, 3), round(a, 3)))
            at = b
        elif b > at:
            at = b if out else at
    if dur - at > 0.12:
        out.append((round(at, 3), round(dur, 3)))
    return out or [(0.0, dur)]


def shift(words, parts):
    """The words on the new clock. Words inside a cut part are gone."""
    out, new = [], 0.0
    for a, b in parts:
        for w in words:
            mid = (w["s"] + w["e"]) / 2
            if a <= mid < b:
                out.append(dict(w, s=round(new + max(0.0, w["s"] - a), 3), e=round(new + min(b, w["e"]) - a, 3)))
        new += b - a
    return out


def cut(src, start, end, words, out: Path, exact=True):
    """(new words, new length) with the quicker copy written to out, or None when there is nothing worth cutting."""
    dur = end - start
    inside = [dict(w, s=w["s"] - start, e=w["e"] - start) for w in words if start - 0.2 <= w["s"] < end]
    parts = keep(_sound(src, start, dur), dur, inside, exact)
    left = sum(b - a for a, b in parts)
    if dur - left < 0.45 or left < 5 or len(parts) > 90:
        return None
    f = ["[0:v]setpts=PTS-STARTPTS,split=" + str(len(parts)) + "".join(f"[i{k}]" for k in range(len(parts))) + ";",
         "[0:a:0]aresample=async=1:first_pts=0,asplit=" + str(len(parts)) + "".join(f"[j{k}]" for k in range(len(parts))) + ";"]
    for k, (a, b) in enumerate(parts):
        f.append(f"[i{k}]trim={a}:{b},setpts=PTS-STARTPTS[v{k}];"
                 f"[j{k}]atrim={a}:{b},asetpts=PTS-STARTPTS,afade=t=in:d=0.012,afade=t=out:st={max(0, b - a - 0.012):.3f}:d=0.012[a{k}];")
    f.append("".join(f"[v{k}][a{k}]" for k in range(len(parts))) + f"concat=n={len(parts)}:v=1:a=1[v][a]")
    p = subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(src), "-filter_complex", "".join(f),
                        "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "14", "-pix_fmt", "yuv420p",
                        "-c:a", "pcm_s16le", str(out)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
                       creationflags=NO_WINDOW)
    if p.returncode or not out.is_file():
        raise RuntimeError("tighten: " + (p.stderr or "")[-300:])
    return shift(inside, parts), round(left, 2)
