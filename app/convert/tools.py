"""The small tools on the Convert page: join PDFs, pick pages, make a PDF smaller, pictures to one PDF, smaller pictures,
make a ZIP, join videos, read a scan, put on a watermark, and save a website as a PDF or a picture. Everything runs on this computer."""
import os
import re
import shutil
import subprocess  # nosec B404 - only FFmpeg and the computer's own browser, with fixed arguments
import tempfile
import zipfile

from core import media
from . import formats as fm

BROWSER = [None]      # set by grabhawk.py: the browser the app's own window uses
# name: (kinds it takes, fewest files, ending of the new file, name of the new file)
TOOLS = {"join_pdf": (("pdf",), 2, ".pdf", "Joined"), "pages_pdf": (("pdf",), 1, ".pdf", ""), "small_pdf": (("pdf",), 1, ".pdf", ""),
         "pics_pdf": (("image",), 1, ".pdf", "Pictures"), "small_pics": (("image",), 1, "", ""), "zip": (None, 1, ".zip", "Files"),
         "join_videos": (("video",), 2, ".mp4", "Joined video"), "web_pdf": ((), 0, ".pdf", "Website"), "web_png": ((), 0, ".png", "Website"),
         "scan_text": (("pdf", "image"), 1, ".pdf", ""), "watermark": (("image", "video"), 1, "", "")}
ONE_EACH = ("small_pdf", "small_pics", "pages_pdf", "scan_text", "watermark")       # these make one new file for every file


def parse_pages(text, n):
    """"1-3, 7, 10-" as page numbers from 0, in the order written."""
    out = []
    for part in str(text or "").replace(" ", "").split(","):
        if not part:
            continue
        m = re.fullmatch(r"(\d{1,5})?(-)?(\d{1,5})?", part)
        if not m or not (m[1] or m[3]):
            raise ValueError(f'"{part[:12]}" is not a page. Write pages like 1-3, 7')
        a = int(m[1] or 1)
        b = int(m[3]) if m[3] else (n if m[2] else a)
        if m[1] and m[3] and 1 <= b < a <= n:            # 12-10: the same pages, last one first
            out += range(a - 1, b - 2, -1)
            continue
        if a < 1 or a > n or b < a:
            raise ValueError(f"This PDF has {n} page{'' if n == 1 else 's'}. Write pages like 1-3, 7")
        out += range(a - 1, min(b, n))
    if not out:
        raise ValueError("Write which pages to keep, like 1-3, 7")
    return out[:5000]


def join_pdf(files, out, progress, cancelled, pages=None):
    import pypdfium2 as pdfium
    new = pdfium.PdfDocument.new()
    try:
        for i, f in enumerate(files):
            if cancelled():
                raise media.Cancelled()
            try:
                doc = fm._pdf_open(f)
            except ValueError as ex:
                raise ValueError(f"{os.path.basename(f)}: {ex}" if len(files) > 1 else str(ex)) from ex
            try:
                new.import_pages(doc, pages)
            finally:
                doc.close()
            progress((i + 1) / len(files), f"{i + 1} of {len(files)}")
        new.save(out)
    finally:
        new.close()


def small_pdf(src, out, level, progress, cancelled):
    """Every page is drawn again as a photo. The file gets small; the text can no longer be selected."""
    dpi, q = {"High": (150, 78), "Balanced": (120, 68), "Small": (96, 55)}.get(level, (120, 68))
    from PIL import Image
    tmp = tempfile.mkdtemp(prefix="grabhawk_pdf_")
    try:
        doc = fm._pdf_open(src)
        pics = []
        try:
            n = len(doc)
            if n > 600:
                raise ValueError("This PDF has more than 600 pages. Split it first with Pick pages.")
            for i in range(n):
                if cancelled():
                    raise media.Cancelled()
                page = doc[i]
                p = os.path.join(tmp, f"{i}.jpg")
                fm._flat(page.render(scale=dpi / 72).to_pil()).save(p, "JPEG", quality=q, optimize=True)
                page.close()
                pics.append(p)
                progress(0.9 * (i + 1) / n, f"Page {i + 1} of {n}")
        finally:
            doc.close()
        ims = [Image.open(p) for p in pics]
        ims[0].save(out, "PDF", resolution=dpi, save_all=True, append_images=ims[1:])
        for im in ims:
            im.close()
        if os.path.getsize(out) >= os.path.getsize(src) * 0.95:
            os.remove(out)
            raise ValueError("This PDF is already small. Making it smaller would only make it worse.")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def pics_pdf(files, out, progress, cancelled):
    from PIL import Image, ImageOps
    ims = []
    for i, f in enumerate(files):
        if cancelled():
            raise media.Cancelled()
        try:
            with Image.open(f) as im:
                n = min(getattr(im, "n_frames", 1) or 1, 500) if im.format == "TIFF" else 1      # a scan can hold many pages
                for k in range(n):
                    im.seek(k)
                    one = fm._flat(ImageOps.exif_transpose(im) if n == 1 else im.copy())
                    one.thumbnail((3000, 3000))
                    ims.append(one)
        except (OSError, SyntaxError, Image.DecompressionBombError) as ex:
            raise ValueError(f"{os.path.basename(f)}: This picture can't be opened. It may be damaged, or too large.") from ex
        progress(0.9 * (i + 1) / len(files), f"{i + 1} of {len(files)}")
    ims[0].save(out, "PDF", resolution=150.0, save_all=True, append_images=ims[1:])


def small_pic(src, out, level):
    """The same kind of picture, smaller. PNG keeps its see-through parts and gets 256 colours."""
    from PIL import Image, ImageOps
    q = {"High": 82, "Balanced": 70, "Small": 50}.get(level, 70)
    with Image.open(src) as im:
        if out.endswith(".webp") and getattr(im, "n_frames", 1) > 1:
            fm._many(im, min(im.n_frames, 1500), out, "WEBP", {}, q, 0)
            im = None
        else:
            im = ImageOps.exif_transpose(im)
        if im is None:
            pass
        elif out.endswith(".png"):
            im = im.convert("RGBA") if im.mode in ("RGBA", "LA", "P") else im.convert("RGB")
            im = im.quantize(256, method=Image.Quantize.FASTOCTREE if im.mode == "RGBA" else Image.Quantize.MEDIANCUT)
            im.save(out, "PNG", optimize=True)
        elif out.endswith(".webp"):
            (im if im.mode in ("RGB", "RGBA") else im.convert("RGBA")).save(out, "WEBP", quality=q, method=6)
        else:
            fm._flat(im).save(out, "JPEG", quality=q, optimize=True, progressive=True)
    if os.path.getsize(out) >= os.path.getsize(src) * 0.97:
        os.remove(out)
        raise ValueError("This picture is already as small as it gets without looking bad.")


def make_zip(files, out, progress, cancelled):
    seen = set()
    total, done = sum(os.path.getsize(f) for f in files) or 1, 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for f in files:
            stem, ext = os.path.splitext(os.path.basename(f))
            name, n = stem + ext, 2
            while name.lower() in seen:
                name, n = f"{stem} ({n}){ext}", n + 1
            seen.add(name.lower())
            with open(f, "rb") as a, z.open(zipfile.ZipInfo.from_file(f, name), "w", force_zip64=True) as b:
                while chunk := a.read(1 << 20):
                    if cancelled():
                        raise media.Cancelled()
                    b.write(chunk)
                    done += len(chunk)
                    progress(min(0.99, done / total), "")


def join_cmd(ff, files, infos, out):
    """One command that puts videos one after another: each is fitted into the first one's shape, with silence where there is no sound."""
    W, H = (max(2, int(infos[0].get(k) or d) // 2 * 2) for k, d in (("width", 1280), ("height", 720)))
    cmd = [ff, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-protocol_whitelist", "file"]
    for f in files:
        cmd += ["-i", f]
    g, ends = [], ""
    for i, info in enumerate(infos):
        g.append(f"[{i}:v:0]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps=30,format=yuv420p[v{i}]")
        if info.get("has_audio"):
            g.append(f"[{i}:a:0]aresample=48000,aformat=channel_layouts=stereo,apad,atrim=duration={info.get('duration') or 1:.3f},asetpts=PTS-STARTPTS[a{i}]")
        else:
            g.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={info.get('duration') or 1:.3f}[a{i}]")
        ends += f"[v{i}][a{i}]"
    g.append(f"{ends}concat=n={len(files)}:v=1:a=1[v][a]")
    return cmd + ["-progress", "pipe:1", "-nostats", "-filter_complex", ";".join(g), "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast",
                  "-crf", "21", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out]


def website(url, out, long=False):
    """A web page as a PDF or a picture, made by the browser that is already on this computer, in a fresh empty profile."""
    exe = BROWSER[0] and BROWSER[0]()
    if not exe:
        raise ValueError("This needs Microsoft Edge or Google Chrome on this computer.")
    prof = tempfile.mkdtemp(prefix="grabhawk_web_")
    try:
        tmp = os.path.join(prof, "page" + os.path.splitext(out)[1])
        how = ["--no-pdf-header-footer", f"--print-to-pdf={tmp}"] if out.endswith(".pdf") else [f"--window-size=1366,{5000 if long else 820}", "--hide-scrollbars", f"--screenshot={tmp}"]
        root = ["--no-sandbox"] if hasattr(os, "geteuid") and os.geteuid() == 0 else []
        try:
            subprocess.run([exe, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--mute-audio", "--virtual-time-budget=9000",  # nosec B603
                            f"--user-data-dir={os.path.join(prof, 'p')}"] + root + how + [url], capture_output=True, timeout=75, creationflags=media.NOWIN)
        except subprocess.TimeoutExpired:
            raise ValueError("The website took too long to open. Try again.") from None
        if not os.path.isfile(tmp) or os.path.getsize(tmp) < 200:
            raise ValueError("The website could not be opened. Check the address and your internet.")
        if long and not out.endswith(".pdf"):
            _crop_bottom(tmp)
        shutil.move(tmp, out)
    finally:
        shutil.rmtree(prof, ignore_errors=True)


def _crop_bottom(path):
    """Cuts the empty part under a short page."""
    import numpy as np
    from PIL import Image
    with Image.open(path) as im:
        im = im.convert("RGB")
        a = np.asarray(im)
        rows = np.nonzero((a != a[-1:, :1]).any(axis=(1, 2)))[0]
        end = min(im.height, int(rows[-1]) + 40) if len(rows) else im.height
        if end < im.height - 60:
            im.crop((0, 0, im.width, max(400, end))).save(path)
