"""Puts a watermark on pictures and videos: a few words, or your own logo."""
import os

from core import media

SPOTS = ("br", "bl", "tr", "tl", "center", "tile")


def _font(size, text):
    from PIL import ImageFont, features
    if all(ord(c) < 0x250 or c in "‘’“”–—…•©®™" for c in text):
        p = media.font_file("Poppins ExtraBold")
        return ImageFont.truetype(p, size) if p else ImageFont.load_default(size)
    if not features.check("raqm"):
        raise ValueError("Write the watermark in English letters, or use a picture of it.")
    for p in (os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "segoeui.ttf"), "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if os.path.isfile(p):
            return ImageFont.truetype(p, size)
    raise ValueError("Write the watermark in English letters, or use a picture of it.")


def layer(W, H, o):
    """A see-through picture as large as the video or photo, with only the watermark on it."""
    from PIL import Image, ImageDraw
    part = {"Small": 0.14, "Balanced": 0.22, "High": 0.36}.get(o.get("level"), 0.22)          # how wide it is
    if o.get("logo"):
        with Image.open(o["logo"]) as im:
            m = im.convert("RGBA")
        w = max(16, int(min(W, H * 1.4) * part))
        m = m.resize((w, max(1, m.height * w // m.width)), Image.LANCZOS)
        if m.height > H * 0.6:
            m = m.resize((max(1, int(m.width * H * 0.6 / m.height)), int(H * 0.6)), Image.LANCZOS)
    else:
        text = o["text"]
        probe = _font(100, text)
        box = probe.getbbox(text)
        size = int(max(11, min(100 * min(W, H * 1.4) * part * (1.25 if len(text) > 14 else 1) / max(1, box[2] - box[0]), H * 0.16)))
        f = _font(size, text)
        edge = max(1, size // 14)
        box = f.getbbox(text, stroke_width=edge)
        m = Image.new("RGBA", (box[2] - box[0] + 4, box[3] - box[1] + 4), (0, 0, 0, 0))
        ImageDraw.Draw(m).text((2 - box[0], 2 - box[1]), text, font=f, fill=(255, 255, 255, 255), stroke_width=edge, stroke_fill=(0, 0, 0, 150))
    m.putalpha(m.getchannel("A").point(lambda v: int(v * o["see"] / 100)))
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gap = max(6, int(min(W, H) * 0.035))
    spot = o.get("spot") if o.get("spot") in SPOTS else "br"
    if spot == "tile":
        m = m.rotate(28, expand=True, resample=Image.BICUBIC)
        dx, dy = int(m.width * 1.35) + gap, int(m.height * 1.2) + gap
        for r, y in enumerate(range(-m.height // 2, H, dy)):
            for x in range(-m.width // 2 - (dx // 2 if r % 2 else 0), W, dx):
                if x > -m.width and y > -m.height:
                    out.alpha_composite(m, (max(0, x), max(0, y)), (max(0, -x), max(0, -y)))
        return out
    x = (W - m.width) // 2 if spot == "center" else gap if spot in ("bl", "tl") else W - m.width - gap
    y = (H - m.height) // 2 if spot == "center" else gap if spot in ("tl", "tr") else H - m.height - gap
    out.alpha_composite(m, (max(0, x), max(0, y)))
    return out


def picture(src, out, o):
    from PIL import Image, ImageOps
    from . import formats as fm
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im).convert("RGBA")
        im.alpha_composite(layer(im.width, im.height, o))
        if out.endswith((".png", ".webp")):
            im.save(out, **({"quality": 92} if out.endswith(".webp") else {}))
        else:
            fm._flat(im).save(out, "JPEG", quality=93)


def video(ff, src, out, o, info, tmp, progress, cancelled):
    W, H = int(info.get("width") or 0) // 2 * 2, int(info.get("height") or 0) // 2 * 2
    if not W or not H:
        raise ValueError("This file has no video in it.")
    png = os.path.join(tmp, "mark.png")
    layer(W, H, o).save(png)
    media.run_ffmpeg([ff, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-protocol_whitelist", "file", "-i", src, "-i", png,
                      "-filter_complex", f"[0:v]scale={W}:{H},setsar=1[a];[a][1:v]overlay=0:0:format=auto,format=yuv420p[v]", "-map", "[v]", "-map", "0:a?",
                      "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                      "-progress", "pipe:1", "-nostats", out], info.get("duration") or 0, progress, cancelled)
