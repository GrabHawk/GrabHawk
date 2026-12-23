"""Turns a time range into a vertical clip: 9:16 layout, bouncy word captions, hook title, cover."""
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import config, follow, roman, tighten
from .media import NO_WINDOW, run

W, H = config.OUT_W, config.OUT_H

# ASS colours are &HBBGGRR. `size` is the ASS font size (line height); _Font turns it into real pixels.
STYLES = {
    "bounce": {"label": "Bounce", "font": "Poppins ExtraBold", "size": 132, "base": "FFFFFF", "active": "00F0FF",
               "strong": "FFFFFF", "outline": 7, "pop": 112, "upper": True, "per": 3},
    "hype": {"label": "Hype", "font": "Anton", "size": 152, "base": "FFFFFF", "active": "3C3CFF",
             "strong": "00D7FF", "outline": 7, "pop": 114, "upper": True, "per": 2},
    "clean": {"label": "Clean", "font": "Poppins ExtraBold", "size": 100, "base": "FFFFFF", "active": "6BD7FF",
              "strong": "FFFFFF", "outline": 5, "pop": 106, "upper": False, "per": 4},
}


def _look(label, font, size, active, base="FFFFFF", per=3, upper=True, outline=7, pop=112, strong=None, **more):
    """One more caption look. Colours here are written the usual way (RRGGBB) and turned round for ASS.
    more: ink (outline colour), box (a box behind the word being said), bar (one behind the whole line), glow, shadow (a solid
    3D shadow), reveal (words stay away until they are said)."""
    def t(c):
        return c[4:6] + c[2:4] + c[0:2] if isinstance(c, str) else c
    return {"label": label, "font": font, "size": size, "base": t(base), "active": t(active), "strong": t(strong or base), "outline": outline,
            "pop": pop, "upper": upper, "per": per, **{k: t(v) for k, v in more.items()}}


STYLES.update({
    "punch": _look("Yellow punch", "Montserrat Black", 122, "FFD400"),
    "green": _look("Green hit", "Anton", 158, "3DFF6E", pop=114),
    "wordbox": _look("Word box", "Poppins ExtraBold", 124, "FFFFFF", box="F2541B", pop=104),
    "bluebox": _look("Blue box", "Rubik ExtraBold", 118, "FFFFFF", box="2F6BFF", pop=104, upper=False),
    "oneword": _look("One big word", "Anton", 230, "FFFFFF", per=1, outline=9, strong="FFD400"),
    "reveal": _look("Word by word", "Montserrat Black", 118, "FFD400", reveal=True),
    "redalert": _look("Red alert", "Archivo Black", 120, "FF3B3B"),
    "darkbar": _look("Dark bar", "Rubik ExtraBold", 98, "FFC83D", bar="101114", outline=0, pop=104, per=4, upper=False),
    "whitebar": _look("White bar", "Rubik ExtraBold", 98, "E0390B", base="17181B", bar="FFFFFF", outline=0, pop=104, per=4, upper=False),
    "neonpink": _look("Neon pink", "Fredoka Bold", 136, "FFB8F4", glow="FF2BD6", ink="5A0A4C", upper=False),
    "neonblue": _look("Neon blue", "Bebas Neue", 172, "A8ECFF", glow="0094FF", ink="06324F"),
    "gold": _look("Gold", "Montserrat Black", 122, "FFC400", base="FFF3C4", glow="FF9A00", ink="4A2A00"),
    "fire": _look("Fire", "Bangers", 168, "FFE14D", glow="FF3D00", ink="6B1200", strong="FF8A3D"),
    "comic": _look("Comic", "Bangers", 160, "FF4D4D", shadow="000000", pop=116),
    "bubble": _look("Bubble", "Luckiest Guy", 138, "5CE1FF", shadow="5A2BFF", ink="2A0F7A", pop=114),
    "candy": _look("Candy", "Fredoka Bold", 136, "6C4DFF", base="FF4F9E", ink="FFFFFF", upper=False),
    "marker": _look("Marker", "Permanent Marker", 122, "FFE600", reveal=True, upper=False),
    "big3d": _look("Big 3D", "Archivo Black", 120, "FFD400", shadow="F2541B"),
})
HOOK = {"font": "Poppins ExtraBold", "size": 96, "ink": "14100E", "box": "FFFFFF", "pad_x": 36, "pad_y": 22, "radius": 26,
        "max_w": 900}
FONT_FILES = {"Poppins ExtraBold": "Poppins-ExtraBold.ttf", "Anton": "Anton-Regular.ttf", "Archivo Black": "ArchivoBlack-Regular.ttf",
              "Montserrat Black": "MontserratBlack.ttf", "Bebas Neue": "BebasNeue.ttf", "Bangers": "Bangers.ttf", "Luckiest Guy": "LuckiestGuy.ttf",
              "Fredoka Bold": "FredokaBold.ttf", "Rubik ExtraBold": "RubikExtraBold.ttf", "Permanent Marker": "PermanentMarker.ttf"}
CAP_MAX_W = 960   # captions never run wider than this, whatever is said


class _Font:
    """Measures text exactly as the renderer will draw it, so every word can be placed by hand: the highlighted
    word can grow without pushing its neighbours, and the heading box fits its text."""
    _cache: dict = {}

    def __init__(self, name):
        import struct
        path = Path(__file__).resolve().parent / "fonts" / FONT_FILES.get(name, FONT_FILES["Poppins ExtraBold"])
        d = path.read_bytes()
        tables = {}
        for i in range(struct.unpack(">H", d[4:6])[0]):
            tag, _, off, _ = struct.unpack(">4sIII", d[12 + 16 * i: 28 + 16 * i])
            tables[tag] = off
        self.upm = struct.unpack(">H", d[tables[b"head"] + 18: tables[b"head"] + 20])[0]
        o = tables[b"OS/2"]
        self.asc, self.desc = struct.unpack(">HH", d[o + 74: o + 78])      # what the renderer sizes the font by
        self.cap = struct.unpack(">h", d[o + 88: o + 90])[0] or int(self.upm * 0.7)
        self.path = str(path)
        self._pil = {}

    @classmethod
    def get(cls, name):
        if name not in cls._cache:
            cls._cache[name] = cls(name)
        return cls._cache[name]

    def em(self, size):
        return size * self.upm / (self.asc + self.desc)

    def width(self, text, size):
        """Pixels wide at this ASS size."""
        try:
            from PIL import ImageFont
            if "f" not in self._pil:
                self._pil["f"] = ImageFont.truetype(self.path, 200)
            return self._pil["f"].getlength(text) * self.em(size) / 200
        except Exception:  # noqa: BLE001 - no measuring library: a fair estimate keeps clips rendering
            return len(text) * self.em(size) * 0.62

    def cap_shift(self, size):
        """How far below the anchor the middle of a capital letter sits when text is centred on a point."""
        return ((self.asc - self.desc) / 2 - self.cap / 2) * size / (self.asc + self.desc)


CAPTION_LEAD = 0.0  # measured: word stamps are within 0.15 s of the voice, so no shift is needed
def install_fonts():
    """Copy the bundled caption fonts next to the data, so captions look the same on every machine and server."""
    src = Path(__file__).resolve().parent / "fonts"
    for f in src.glob("*.ttf"):
        if not (config.FONTS_DIR / f.name).exists():
            shutil.copyfile(f, config.FONTS_DIR / f.name)


LAYOUTS = {"follow": "Follow the speaker (fills the screen)", "duo": "Two people, one above the other", "blur": "Full frame + blurred fill", "zoom": "Zoomed in + blurred fill", "crop": "Fill the screen (centre crop)",
           "gameplay": "Gameplay fills the screen, facecam in the corner"}


def _ts(t):
    t = max(0.0, t)
    h, m = int(t // 3600), int(t % 3600 // 60)
    return f"{h}:{m:02d}:{t % 60:05.2f}"


def _clean(text):
    return re.sub(r"[\x00-\x1f\x7f]+", " ", re.sub(r"[{}\\]", "", str(text))).strip()


def _key(word):
    return re.sub(r"[^a-z0-9']", "", word.lower())


_JOINERS = set("and but or so because that which who when where if then than to of in on at for with from by as is are was were the a an i "
               "aur lekin magar ya kyunki jo jab agar ke ka ki ko se me mein par".split())


def _groups(words, per):
    """The words that are on the screen together: one spoken phrase in parts of about the same length, broken at a comma
    or before a small joining word, so nobody reads "ask a" alone."""
    out, cur = [], []
    for w in words:
        if cur and (w["s"] - cur[-1]["e"] > 0.45 or cur[-1]["w"][-1:] in ".?!\u0964"):
            out += _share(cur, per)
            cur = []
        cur.append(w)
    return out + (_share(cur, per) if cur else [])


def _share(ws, per):
    n = len(ws)
    ideal = n / -(-n // per)
    best, prev = [0.0] + [1e18] * n, [0] * (n + 1)
    for b in range(1, n + 1):
        for a in range(max(0, b - per), b):
            k = b - a
            if k > 1 and sum(len(w["w"]) for w in ws[a:b]) > 16:
                continue
            cost = (k - ideal) ** 2 + (0.6 if k == 1 < per else 0)
            if b < n:
                last, nxt = ws[b - 1]["w"], ws[b]["w"].lower()
                cost += (-1.2 if last[-1:] in ",;:" else 0) + (1.3 if last.lower() in _JOINERS else 0) - (0.4 if nxt in _JOINERS else 0)
            if best[a] + cost < best[b]:
                best[b], prev[b] = best[a] + cost, a
    cut, b = [], n
    while b:
        cut.append(ws[prev[b]:b])
        b = prev[b]
    return cut[::-1]


def geometry(src_w, src_h, layout):
    """Where the video sits in the 1080x1920 frame, and where hook and captions go."""
    if src_h >= src_w and layout != "crop":
        layout = "crop"  # already vertical or square: nothing to gain from a blurred fill
    if layout == "blur":
        fg_h = min(H, int(round(W * src_h / src_w / 2)) * 2)
    elif layout == "zoom":
        fg_h = 1000
    else:
        fg_h = H
    top = (H - fg_h) // 2
    if layout in ("crop", "gameplay", "follow", "duo"):
        return (layout, fg_h, 130, 1010) if layout == "duo" else (layout, fg_h, 300, 1380)      # two people: words over the line between them
    return layout, fg_h, max(230, top - 190), min(1640, top + fg_h + 180)


def _hook_events(hook, dur, y):
    """The heading: dark text in a white rounded box that fits it, on one line or two balanced ones."""
    f, size = _Font.get(HOOK["font"]), HOOK["size"]
    words = hook.split()
    if not words:
        return []
    lines = [" ".join(words)]
    if f.width(lines[0], size) > HOOK["max_w"] and len(words) > 1:      # two lines, split where they come out most even
        cut = min(range(1, len(words)), key=lambda i: max(f.width(" ".join(words[:i]), size), f.width(" ".join(words[i:]), size)))
        lines = [" ".join(words[:cut]), " ".join(words[cut:])]
    widest = max(f.width(l, size) for l in lines)
    if widest > HOOK["max_w"]:
        size = max(40, int(size * HOOK["max_w"] / widest))
        widest = max(f.width(l, size) for l in lines)
    line_h = f.em(size) * 1.16
    bw, bh = widest + 2 * HOOK["pad_x"], line_h * len(lines) + 2 * HOOK["pad_y"]
    x0, y0, r = (W - bw) / 2, y - bh / 2, min(HOOK["radius"], bh / 2)
    x1, y1 = x0 + bw, y0 + bh
    n = lambda v: f"{v:.0f}"                                                         # noqa: E731
    box = (f"m {n(x0 + r)} {n(y0)} l {n(x1 - r)} {n(y0)} b {n(x1)} {n(y0)} {n(x1)} {n(y0)} {n(x1)} {n(y0 + r)} "
           f"l {n(x1)} {n(y1 - r)} b {n(x1)} {n(y1)} {n(x1)} {n(y1)} {n(x1 - r)} {n(y1)} "
           f"l {n(x0 + r)} {n(y1)} b {n(x0)} {n(y1)} {n(x0)} {n(y1)} {n(x0)} {n(y1 - r)} "
           f"l {n(x0)} {n(y0 + r)} b {n(x0)} {n(y0)} {n(x0)} {n(y0)} {n(x0 + r)} {n(y0)}")
    span = f"{_ts(0)},{_ts(dur)}"
    ev = [f"Dialogue: 3,{span},Hook,,0,0,0,,{{\\an7\\pos(0,0)\\fad(160,0)\\c&H{HOOK['box']}&\\p1}}{box}{{\\p0}}"]
    for i, line in enumerate(lines):
        cy = y - line_h * (len(lines) - 1) / 2 + i * line_h - f.cap_shift(size)
        ev.append(f"Dialogue: 4,{span},Hook,,0,0,0,,{{\\an5\\pos({W // 2},{cy:.0f})\\fad(160,0)\\fs{size}}}{line}")
    return ev


def looks():
    """The looks as the page draws them, in ordinary colours."""
    def web(c):
        return f"#{c[4:6]}{c[2:4]}{c[0:2]}" if c else ""
    return {k: {"font": v["font"], "base": web(v["base"]), "active": web(v["active"]), "upper": v["upper"], "line": bool(v["outline"]), "ink": web(v.get("ink") or "000000"),
                **{x: web(v.get(x) or "") for x in ("box", "bar", "glow", "shadow")}} for k, v in STYLES.items()}


def _round(x0, y0, x1, y1, r):
    """A rounded box as an ASS drawing."""
    x0, y0, x1, y1, r = (int(round(v)) for v in (x0, y0, x1, y1, min(r, (x1 - x0) / 2, (y1 - y0) / 2)))
    return (f"m {x0 + r} {y0} l {x1 - r} {y0} b {x1} {y0} {x1} {y0} {x1} {y0 + r} l {x1} {y1 - r} b {x1} {y1} {x1} {y1} {x1 - r} {y1} "
            f"l {x0 + r} {y1} b {x0} {y1} {x0} {y1} {x0} {y1 - r} l {x0} {y0 + r} b {x0} {y0} {x0} {y0} {x0 + r} {y0}")


def build_ass(words, start, end, hook, style_name, highlight, hook_y, cap_y) -> str:
    st = STYLES.get(style_name, STYLES["bounce"])
    words = [dict(w, s=w["s"] - CAPTION_LEAD, e=w["e"] - CAPTION_LEAD) for w in words]
    strong = {_key(h) for h in highlight if _key(h)}
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{st['font']},{st['size']},&H00{st['base']},&H00{st['base']},&H00{st.get('ink') or '000000'},&H00{st.get('shadow') or '000000'},0,0,0,0,100,100,0,0,1,{st['outline']},{9 if st.get('shadow') else 0},5,0,0,0,1
Style: Hook,{HOOK['font']},{HOOK['size']},&H00{HOOK['ink']},&H00{HOOK['ink']},&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    dur = end - start
    ev = _hook_events(_clean(hook), dur, hook_y)
    f = _Font.get(st["font"])
    inside = [dict(w, w=_clean(w["w"])) for w in words if w["s"] >= start - 0.05 and w["s"] < end]
    inside = sorted((w for w in inside if w["w"]), key=lambda w: w["s"])
    for i, w in enumerate(inside[:-1]):
        w["e"] = max(w["s"], min(w["e"], inside[i + 1]["s"]))
    groups = _groups(inside, st["per"])
    for gi, g in enumerate(groups):
        g_start = max(0.0, g[0]["s"] - start)
        g_end = min(g[-1]["e"] + 0.25, groups[gi + 1][0]["s"] if gi + 1 < len(groups) else end) - start
        if g_end - g_start < 0.02:
            continue
        texts = []
        for x in g:
            t = re.sub(r"[.,;:]+$", "", x["w"])
            texts.append(t.upper() if st["upper"] else t)
        if not all(roman.drawable(t) for t in texts):
            # A script the caption font cannot draw (Japanese, Thai, Chinese...): its words cannot be measured, so
            # they are not placed one by one. The line is drawn whole and centred, in a font the system has for it.
            line = " ".join(texts)
            fs = max(44, min(int(st["size"] * 0.7), int(1500 / max(1, len(line)) * 1.6)))
            ev.append(f"Dialogue: 1,{_ts(g_start)},{_ts(g_end)},Cap,,60,60,0,,{{\\an5\\pos({W // 2},{cap_y:.0f})\\q0\\fs{fs}}}{line}")
            continue
        size = st["size"]
        gap = f.width("n n", size) - 2 * f.width("n", size) + (2 * st["outline"] + 6) * size / st["size"]   # a space, plus room for both outlines
        total = sum(f.width(t, size) for t in texts) + gap * (len(texts) - 1)
        if total > CAP_MAX_W:                                  # a long phrase: shrink it to fit, never run off the frame
            size = max(36, int(size * CAP_MAX_W / total))
            gap = f.width("n n", size) - 2 * f.width("n", size) + (2 * st["outline"] + 6) * size / st["size"]   # a space, plus room for both outlines
            total = sum(f.width(t, size) for t in texts) + gap * (len(texts) - 1)
        cy = cap_y - f.cap_shift(size)
        x = (W - total) / 2
        p = st["pop"]
        ch, pad = f.em(size) * f.cap / f.upm, size * 0.11      # the height of a capital letter, and the room a box leaves around the words
        if st.get("bar"):
            ev.append(f"Dialogue: 0,{_ts(g_start)},{_ts(g_end)},Hook,,0,0,0,,{{\\an7\\pos(0,0)\\c&H{st['bar']}&\\1a&H14&\\p1}}"
                      f"{_round(x - pad * 2, cap_y - ch / 2 - pad * 1.7, x + total + pad * 2, cap_y + ch / 2 + pad * 1.7, pad * 1.5)}{{\\p0}}")

        def halo(a, b, tags, t):     # the same word underneath, as light
            if st.get("glow"):
                ev.append(f"Dialogue: 0,{_ts(a)},{_ts(b)},Cap,,0,0,0,,{{{tags}\\1a&HFF&\\3c&H{st['glow']}&\\3a&H18&\\bord{st['outline'] + 13}\\blur13}}{t}")
        for i, (w, t) in enumerate(zip(g, texts)):
            wd = f.width(t, size)
            p = max(104, min(st["pop"], 100 + int(2200 / max(wd, 1))))   # long words grow less, so they never touch their neighbours
            pos = f"\\an5\\pos({x + wd / 2:.0f},{cy:.0f})\\fs{size}"
            x += wd + gap
            a = max(g_start, w["s"] - start)
            b = (g[i + 1]["s"] - start) if i + 1 < len(g) else g_end
            base = st["strong"] if _key(w["w"]) in strong else st["base"]
            if a - g_start >= 0.02 and not st.get("reveal"):                          # waiting to be said
                halo(g_start, a, pos, t)
                ev.append(f"Dialogue: 1,{_ts(g_start)},{_ts(a)},Cap,,0,0,0,,{{{pos}\\c&H{base}&}}{t}")
            if b - a >= 0.02:                                                         # being said: colour and a quick pop, in front
                halo(a, b, pos, t)
                flat = ""
                if st.get("box"):
                    x0 = x - gap - wd
                    ev.append(f"Dialogue: 1,{_ts(a)},{_ts(b)},Hook,,0,0,0,,{{\\an7\\pos(0,0)\\c&H{st['box']}&\\p1}}"
                              f"{_round(x0 - pad * 1.25, cap_y - ch / 2 - pad * 1.3, x0 + wd + pad * 1.25, cap_y + ch / 2 + pad * 1.3, pad * 1.2)}{{\\p0}}")
                    flat = "\\bord0"
                ev.append(f"Dialogue: 2,{_ts(a)},{_ts(b)},Cap,,0,0,0,,{{{pos}{flat}\\c&H{st['active']}&\\fscx94\\fscy94"
                          f"\\t(0,90,\\fscx{p}\\fscy{p})\\t(90,200,\\fscx{p - 5}\\fscy{p - 5})}}{t}")
            if g_end - b >= 0.02:                                                     # said
                halo(b, g_end, pos, t)
                ev.append(f"Dialogue: 1,{_ts(b)},{_ts(g_end)},Cap,,0,0,0,,{{{pos}\\c&H{base}&\\fscx{p - 5}\\fscy{p - 5}"
                          f"\\t(0,90,\\fscx100\\fscy100)}}{t}")
    return head + "\n".join(ev) + "\n"


PIP_W = 380            # how wide the facecam is in the 1080-wide frame
PIP_MARGIN = 26


def _follow_filter(cam, src_w, src_h):
    """The tall picture that stays on the speaker (see follow.py). Shots without a face are shown whole, over a blurred fill, and
    shots with two people can be shown one above the other. The moves are in cam.txt and duo.txt, for ffmpeg's crop steps."""
    moving, big = len(set(cam["x"])) > 1, max(2, int(round(src_w * H / src_h / 2)) * 2)
    x0 = int(round(cam["x"][0] * big / 2)) * 2
    crop = f"scale={big}:{H}," + ("sendcmd=f=cam.txt," if moving else "") + f"crop@cam={W}:{H}:{x0}:0,setsar=1"
    duo = cam.get("duo")
    names = ["c"] + (["a", "b"] if cam["full"] else []) + (["d", "e"] if duo else [])
    out = f"[0:v]fps={config.OUT_FPS}" + (f",split={len(names)}" if len(names) > 1 else "") + "".join(f"[{n}]" for n in names) + f";[c]{crop}[s0];"
    last = 0

    def when(spans):
        return "+".join(f"between(n,{a},{b - 1})" for a, b in spans)
    if cam["full"]:
        fg_h = min(H, int(round(W * src_h / src_w / 2)) * 2)
        out += (f"[a]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,boxblur=6:2,scale={W}:{H},eq=brightness=-0.14:saturation=1.15[bg];"
                f"[b]scale={W}:{fg_h}[fg];[bg][fg]overlay=0:(H-h)/2,setsar=1[whole];[s0][whole]overlay=enable='{when(cam['full'])}'[s1];")
        last = 1
    if duo:
        w, h = int(duo["w"] * src_w / 2) * 2, int(duo["h"] * src_h / 2) * 2
        _a, _b, x1, y1, x2, y2 = duo["shots"][0]
        out += (f"[d]sendcmd=f=duo.txt,crop@up={w}:{h}:{int(x1 * src_w)}:{int(y1 * src_h)},scale={W}:{H // 2},setsar=1[up];"
                f"[e]sendcmd=f=duo.txt,crop@low={w}:{h}:{int(x2 * src_w)}:{int(y2 * src_h)},scale={W}:{H // 2},setsar=1[low];"
                f"[up][low]vstack,drawbox=y={H // 2 - 3}:h=6:t=fill:color=black[two];[s{last}][two]overlay=enable='{when([s[:2] for s in duo['shots']])}'[s2];")
        last = 2
    return out[:-1].removesuffix(f"[s{last}]") + "[v0];"


def _filter(layout, fg_h, facecam=None):
    if layout == "gameplay" and facecam:
        # The game fills the screen, and the webcam sits in the top corner of it, so a viewer sees
        # the play and the face at the same time.
        fx, fy, fw, fh = (int(v) for v in facecam)
        if fw > 8 and fh > 8:
            pip_h = max(2, int(round(PIP_W * fh / fw)))
            return (f"[0:v]fps={config.OUT_FPS},split=2[base][fc];"
                    f"[base]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1[b];"
                    f"[fc]crop={fw}:{fh}:{fx}:{fy},scale={PIP_W}:{pip_h},setsar=1[p];"
                    f"[b][p]overlay={W - PIP_W - PIP_MARGIN}:{PIP_MARGIN}[v0];")
    if layout == "crop" or (layout == "gameplay" and not facecam):
        return f"[0:v]fps={config.OUT_FPS},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1[v0];"
    return (f"[0:v]fps={config.OUT_FPS},split=2[a][b];"
            f"[a]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,boxblur=6:2,"
            f"scale={W}:{H},eq=brightness=-0.14:saturation=1.15[bg];"
            f"[b]scale={W}:{fg_h}:force_original_aspect_ratio=increase,crop={W}:{fg_h}[fg];"
            f"[bg][fg]overlay=0:(H-h)/2,setsar=1[v0];")


def _hook_y(layout, hook_y, facecam=None):
    """Where the heading goes. In the gameplay layout the webcam sits in the top corner, so a heading
    across the top would run under it: it goes just below the picture instead."""
    if layout == "gameplay" and facecam and len(facecam) == 4 and facecam[2] > 8:
        return PIP_MARGIN + int(round(PIP_W * facecam[3] / facecam[2])) + 32
    return hook_y


def loudest_moment(src: Path, start: float, end: float):
    """Seconds into the clip where the sound peaks (the reaction), skipping the first second and the last one.
    None when the clip is too short or the audio can't be read."""
    import numpy as np
    dur = end - start
    if dur < 4:
        return None
    try:
        p = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{start:.2f}", "-t", f"{dur:.2f}", "-i", str(src), "-vn",
                            "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True, timeout=120,
                           creationflags=NO_WINDOW)
        a = np.frombuffer(p.stdout, dtype=np.int16).astype(np.float32)
    except Exception:  # noqa: BLE001
        return None
    win = 2000                                   # a quarter of a second at 8 kHz
    n = len(a) // win
    if n < 12:
        return None
    rms = np.sqrt((a[: n * win].reshape(n, win) ** 2).mean(axis=1))
    lo, hi = 4, n - 5                            # not in the first second, and room for the zoom to end
    if hi <= lo or rms[lo:hi].max() < 1.6 * (np.median(rms) + 1):
        return None                              # no clear peak: a zoom would land on nothing
    return (lo + int(rms[lo:hi].argmax()) + 0.5) * 0.25


def _punch(t):
    """A quick 12% zoom-in on the peak: in over 0.15 s, held 0.5 s, out over 0.3 s."""
    a, b = t - 0.15, t + 0.8
    z = f"1+0.12*clip(min((on/{config.OUT_FPS}-{a:.2f})/0.15,({b:.2f}-on/{config.OUT_FPS})/0.3),0,1)"
    return (f"[v0]zoompan=z='{z}':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={W}x{H}:fps={config.OUT_FPS}[vz];")


_qsv_ok = None
RENDER_SECONDS = 600      # one clip's video encode; far beyond normal, so a frozen encoder is stopped, not waited on


def render_clip(src: Path, out_dir: Path, name: str, clip: dict, words: list, src_w: int, src_h: int) -> dict:
    """Writes <name>.mp4, <name>.jpg and <name>.ass into out_dir. Returns file names."""
    out_dir.mkdir(parents=True, exist_ok=True)
    start, end = clip["start"], clip["end"]
    work = Path(tempfile.mkdtemp(prefix="pk"))
    try:
        quick = None
        if clip.get("tight"):
            try:
                quick = tighten.cut(src, start, end, words, work / "quick.mkv", clip.get("exact_words", True))
            except Exception as e:  # noqa: BLE001 - the clip is still made, with its pauses
                print(f"tighten: {type(e).__name__}: {str(e)[:200]}")
        if quick:
            src, words, start, end = work / "quick.mkv", quick[0], 0.0, quick[1]
        out = _render_all(work, src, out_dir, name, dict(clip), words, start, end, src_w, src_h)
        out["secs"] = round(end - start, 1)
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _render_all(work, src, out_dir, name, clip, words, start, end, src_w, src_h) -> dict:
    want, cam = clip.get("layout", "follow"), None
    if want in ("follow", "duo"):
        try:
            cam = follow.plan(src, start, end, src_w, src_h, duo=want == "duo")
        except Exception as e:  # noqa: BLE001 - the clip is still made, with the whole picture in it
            print(f"follow: {type(e).__name__}: {str(e)[:200]}")
        want = "blur" if not cam else "duo" if cam.get("duo") else "follow"
    layout, fg_h, hook_y, cap_y = geometry(src_w, src_h, want)
    face = clip.get("facecam")
    if layout == "gameplay" and not (face and len(face) == 4):
        layout = "crop"     # no webcam found: the game fills the screen, which is still the right shape
    hook_y = _hook_y(layout, hook_y, face)
    ass = build_ass(words if clip.get("captions", True) else [], start, end, clip.get("hook", ""), clip.get("style", "bounce"),
                    clip.get("highlight_words", []), hook_y, cap_y)
    # The clip is made in a short work folder and moved into place afterwards. The caption step of ffmpeg cannot
    # open files whose full path is longer than 260 characters on Windows, which a data folder deep inside other
    # folders easily reaches. Inside the work folder every name is short and relative (a drive colon would also
    # break the filter syntax).
    punch = loudest_moment(src, start, end) if clip.get("punch") else None
    return _render_in(work, src, out_dir, name, start, end, layout, fg_h, ass, face=face, punch=punch,
                      cam=(cam, src_w, src_h) if cam and layout in ("follow", "duo") else None)


def _render_in(work: Path, src: Path, out_dir: Path, name: str, start, end, layout, fg_h, ass: str, face=None, punch=None, cam=None) -> dict:
    global _qsv_ok
    (work / f"{name}.ass").write_text(ass, encoding="utf-8")
    (work / "f").mkdir()
    for f in config.FONTS_DIR.glob("*.ttf"):
        shutil.copyfile(f, work / "f" / f.name)
    zoom = _punch(punch) if punch else ""
    if cam:
        plan, src_w, src_h = cam
        (work / "cam.txt").write_text(follow.commands(plan["x"], max(2, int(round(src_w * H / src_h / 2)) * 2), config.OUT_FPS), encoding="ascii")
        if plan.get("duo"):
            (work / "duo.txt").write_text(follow.duo_commands(plan["duo"], src_w, src_h, config.OUT_FPS), encoding="ascii")
    fc = (_follow_filter(*cam) if cam else _filter(layout, fg_h, face)) + zoom + f"[{'vz' if zoom else 'v0'}]ass={name}.ass:fontsdir=f[v]"
    base = ["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.2f}", "-t", f"{end - start:.2f}", "-i", str(src),
            "-filter_complex", fc, "-map", "[v]", "-map", "0:a:0?", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-movflags", "+faststart", "-pix_fmt"]
    encoders = []
    if _qsv_ok is not False:
        encoders.append(("qsv", ["nv12", "-c:v", "h264_qsv", "-global_quality", "23", "-preset", "fast"]))
    encoders.append(("x264", ["yuv420p", "-c:v", "libx264", "-crf", "21", "-preset", "veryfast"]))
    err = None
    for label, enc in encoders:
        p = subprocess.run(base + enc + [f"{name}.mp4"], cwd=work, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", creationflags=NO_WINDOW, timeout=RENDER_SECONDS)
        if p.returncode == 0:
            if label == "qsv":
                _qsv_ok = True
            break
        err = p.stderr[-1200:]
        if label == "qsv":
            _qsv_ok = False
    else:
        raise RuntimeError(f"Render failed: {err}")
    cover_t = min(1.2, (end - start) / 2)
    run(["ffmpeg", "-y", "-v", "error", "-ss", f"{cover_t:.2f}", "-i", f"{name}.mp4", "-frames:v", "1",
         "-q:v", "3", f"{name}.jpg"], cwd=work)
    for ext in ("mp4", "jpg", "ass"):
        shutil.move(str(work / f"{name}.{ext}"), str(out_dir / f"{name}.{ext}"))
    return {"file": f"{name}.mp4", "cover": f"{name}.jpg", "layout": layout}
