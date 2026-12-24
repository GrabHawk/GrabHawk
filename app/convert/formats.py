"""What a file can become, and the converters that are not FFmpeg.

Every kind of file GrabHawk can change:
  video     -> other video types, GIF, audio, or one picture from it   (FFmpeg, core/media.py)
  audio     -> other audio types                                      (FFmpeg)
  picture   -> JPG, PNG, WEBP, BMP, TIFF, GIF, ICO, PDF               (Pillow)
  captions  -> SRT, VTT, ASS, TXT                                     (core/media.py)
  documents -> PDF, Word, OpenDocument, RTF, TXT, HTML, Excel, CSV, PowerPoint
               (LibreOffice, a free office app; only when it is installed, GrabHawk offers to install it)
  PDF       -> pictures of the pages (PNG, JPG), plain text (pypdfium2), Word or OpenDocument (LibreOffice)
  HEIC      -> any picture type (pi-heif reads iPhone photos)
  SVG       -> PNG or PDF (LibreOffice)
  archives  -> ZIP, TAR.GZ, TAR, 7Z, or unpacked into a folder (ZIP and TAR always; 7Z and RAR with the free 7-Zip)
Programs and disk images get a clear message instead of a broken file.
"""
import hashlib
import os
import pathlib
import shutil
import subprocess  # nosec B404 - fixed LibreOffice command, file paths as separate arguments, no shell
import sys
import tempfile

from core import media
from core import security as sec

WIN = sys.platform.startswith("win")
NOWIN = 0x08000000 if WIN else 0

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".jfif", ".webp", ".bmp", ".gif", ".tif", ".tiff", ".ico", ".tga", ".ppm", ".pgm", ".pbm", ".dib", ".avif", ".heic", ".heif"}
PDF_EXT = {".pdf"}
DRAW_EXT = {".svg"}
ARC_EXT = {".zip", ".tar", ".tgz", ".gz", ".tbz2", ".bz2", ".txz", ".xz", ".7z", ".rar"}
ARC_FMTS = ("FOLDER", "ZIP", "TGZ", "TAR", "7Z")
PDF_FMTS = {"image": ("PNG", "JPG"), "doc": ("TXT", "DOCX", "ODT")}
SUB_EXT = {".srt", ".vtt"}
WORD_EXT = {".doc", ".docx", ".odt", ".rtf", ".txt", ".html", ".htm", ".wpd", ".pages"}
SHEET_EXT = {".xls", ".xlsx", ".ods", ".csv", ".tsv"}
SLIDE_EXT = {".ppt", ".pptx", ".odp", ".key"}
DOC_EXT = WORD_EXT | SHEET_EXT | SLIDE_EXT | DRAW_EXT
_PROG = "Programs and disk images can't be turned into other kinds of files."
NOT_YET = {e: _PROG for e in (".exe", ".msi", ".dll", ".apk", ".dmg", ".iso", ".img", ".bin", ".sys", ".bat", ".cmd", ".ps1", ".lnk", ".app", ".deb", ".rpm")}

IMAGE_FMTS = ("JPG", "PNG", "WEBP", "BMP", "TIFF", "GIF", "ICO", "PDF")
SUB_FMTS = ("SRT", "VTT", "ASS", "TXT")
LO_FMT = {   # what we ask LibreOffice for, and the file ending it writes
    "PDF": ("pdf", ".pdf"), "DOCX": ("docx", ".docx"), "ODT": ("odt", ".odt"), "RTF": ("rtf", ".rtf"),
    "TXT": ("txt:Text (encoded):UTF8", ".txt"), "HTML": ("html", ".html"), "XLSX": ("xlsx", ".xlsx"), "ODS": ("ods", ".ods"),
    "CSV": ("csv", ".csv"), "PPTX": ("pptx", ".pptx"), "ODP": ("odp", ".odp"), "PNG": ("png", ".png")}
DOC_FMTS = {"word": ("PDF", "DOCX", "ODT", "RTF", "TXT", "HTML"), "sheet": ("PDF", "XLSX", "ODS", "CSV", "HTML"), "slide": ("PDF", "PPTX", "ODP"),
            "draw": ("PNG", "PDF")}

ALL_EXT = media.VIDEO_EXT | media.AUDIO_EXT | IMAGE_EXT | SUB_EXT | DOC_EXT | PDF_EXT | ARC_EXT
MAX_ARC = 4 * 1024 ** 3          # the archive itself
MAX_UNPACKED = 12 * 1024 ** 3    # everything inside it together, so a "zip bomb" stops early
MAX_MEMBERS = 100_000

try:  # iPhone photos (HEIC) open like any other picture once this is loaded
    from pi_heif import register_heif_opener   # decoding only (no GPL encoder inside)
    register_heif_opener()
    HEIF = True
except Exception:  # noqa: BLE001 - only HEIC needs it
    HEIF = False
MAX_IMAGE = 300 * 1048576
MAX_DOC = 300 * 1048576

# Short names and one line under each format button. The page translates them.
LABEL = {
    "MP4": "Plays almost everywhere", "MKV": "Keeps every track", "WEBM": "For the web", "MOV": "Apple and editing apps", "AVI": "Older players",
    "WMV": "Older Windows players", "M4V": "Apple TV and iTunes", "FLV": "Old Flash video", "TS": "TV and streaming", "3GP": "Very old phones",
    "GIF": "Short moving picture, no sound", "MP3": "Music, plays everywhere", "M4A": "Small, good sound", "WAV": "Full quality, big file",
    "FLAC": "Full quality, smaller than WAV", "OPUS": "Smallest for voice", "OGG": "Open format", "AAC": "Phones and cars", "WMA": "Older Windows players",
    "AIFF": "Full quality, Apple", "AC3": "Home cinema sound",
    "JPG": "Photo, small file", "PNG": "Sharp, keeps see-through parts", "WEBP": "Small, for websites", "BMP": "Plain picture, big file", "TIFF": "For printing",
    "ICO": "Icon for apps and websites", "PDF": "Opens on every computer and phone",
    "SRT": "Works with almost every player", "VTT": "For websites and YouTube", "ASS": "With the caption style", "TXT": "Just the words",
    "DOCX": "Microsoft Word", "ODT": "LibreOffice Writer", "RTF": "Opens in any word app", "HTML": "A web page", "XLSX": "Microsoft Excel",
    "ODS": "LibreOffice Calc", "CSV": "Plain table, for any app", "PPTX": "Microsoft PowerPoint", "ODP": "LibreOffice Impress",
    "FOLDER": "Unpack everything into a folder", "ZIP": "Opens on every computer", "TGZ": "TAR.GZ, common on Linux and Mac",
    "TAR": "Not packed smaller", "7Z": "Smallest archive (needs 7-Zip)",
}
PDF_LABEL = {"PNG": "One sharp picture per page", "JPG": "One photo per page, small files", "TXT": "Only the words",
             "DOCX": "Editable in Word (the layout may move)", "ODT": "Editable in LibreOffice (the layout may move)"}


def kind_of(path):
    ext = os.path.splitext(str(path))[1].lower()
    if ext in media.VIDEO_EXT:
        return "video"
    if ext in media.AUDIO_EXT:
        return "audio"
    if ext in IMAGE_EXT:
        return "image"
    if ext in SUB_EXT:
        return "subs"
    if ext in DOC_EXT:
        return "doc"
    if ext in PDF_EXT:
        return "pdf"
    if ext in ARC_EXT:
        return "archive"
    return ""


def doc_family(path):
    ext = os.path.splitext(str(path))[1].lower()
    return "sheet" if ext in SHEET_EXT else "slide" if ext in SLIDE_EXT else "draw" if ext in DRAW_EXT else "word"


def clean_path(path):
    """A file the person chose: real, readable, not in a system folder, and a kind GrabHawk can convert."""
    p = str(path if path is not None else "").strip().strip('"')
    ext = os.path.splitext(p)[1].lower()
    if ext in NOT_YET:
        raise sec.ValidationError(NOT_YET[ext])
    if ext in (".gz", ".bz2", ".xz") and not p.lower().endswith((".tar.gz", ".tar.bz2", ".tar.xz")):
        raise sec.ValidationError("Only .tar.gz, .tar.bz2 and .tar.xz archives can be opened. A single packed file is not supported.")
    return media.clean_media_path(p, ALL_EXT, extra_forbidden(), max_bytes=4 * 1024 ** 3)


_EXTRA = []


def extra_forbidden():
    return tuple(_EXTRA)


def set_forbidden(dirs):
    _EXTRA[:] = list(dirs)


# ------------------------------------------------------------------ LibreOffice
def office():
    """Full path of LibreOffice's soffice, or "" when it is not installed."""
    cands = []
    if WIN:
        for env in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            base = os.environ.get(env, "")
            if base:
                cands.append(os.path.join(base, "LibreOffice", "program", "soffice.exe"))
    elif sys.platform == "darwin":
        cands.append("/Applications/LibreOffice.app/Contents/MacOS/soffice")
    for n in ("soffice", "libreoffice"):
        w = shutil.which(n)
        if w:
            cands.append(w)
    return next((c for c in cands if c and os.path.isfile(c)), "")


def sevenzip():
    """Full path of 7-Zip (7z.exe / 7z / 7zz), or "" when it is not installed. It opens 7Z and RAR archives."""
    cands = []
    if WIN:
        for env in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            base = os.environ.get(env, "")
            if base:
                cands.append(os.path.join(base, "7-Zip", "7z.exe"))
    for n in ("7z", "7zz", "7za"):
        w = shutil.which(n)
        if w:
            cands.append(w)
    return next((c for c in cands if c and os.path.isfile(c)), "")


def arc_type(path):
    p = str(path).lower()
    if p.endswith((".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz", ".tar")):
        return "tar"
    return os.path.splitext(p)[1].lstrip(".")


def pdfium_ok():
    try:
        import pypdfium2  # noqa: F401
        return True
    except ImportError:
        return False


def pillow_ok():
    try:
        import PIL  # noqa: F401
        return True
    except ImportError:
        return False


# ------------------------------------------------------------------ what a file can become
def _fmt(f, rec=False):
    return {"f": f, "d": LABEL.get(f, ""), "rec": rec}


def targets(path, info):
    """Every format this one file can be turned into, grouped for the page. info is media.probe() for video and audio."""
    k = kind_of(path)
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    same = {"jpeg": "JPG", "jfif": "JPG", "tif": "TIFF", "htm": "HTML", "aif": "AIFF", "tgz": "TGZ", "gz": "TGZ"}.get(ext, ext.upper())
    groups, popular, needs = [], [], {}
    if k in ("video", "audio"):
        v, a = bool(info.get("has_video")), bool(info.get("has_audio"))
        needs["ffmpeg"] = bool(media.tool("ffmpeg"))
        if v:
            groups.append({"id": "video", "label": "Video", "fmts": [_fmt(f) for f in media.VIDEO_FMTS] + [_fmt("GIF")]})
        if a:
            groups.append({"id": "audio", "label": "Sound only", "fmts": [_fmt(f) for f in media.AUDIO_FMTS if not (not v and f == same)]})
        if v:
            groups.append({"id": "frame", "label": "One picture from the video", "fmts": [{"f": "JPG", "d": "A photo of the first second"}, {"f": "PNG", "d": "A sharp still of the first second"}]})
        if v:
            popular = [{"f": "MP4", "d": "Plays on every phone and computer", "rec": True}]
            if (info.get("size") or 0) > 16 * 1048576:
                popular.append({"f": "MP4", "preset": "wa", "d": "Small enough for WhatsApp (under 16 MB)", "name": "WhatsApp size"})
            if a:
                popular.append({"f": "MP3", "d": "Keep only the sound"})
            popular.append({"f": "GIF", "d": "Short moving picture, first 60 seconds"})
        elif a:
            popular = [_fmt(f) for f in ("MP3", "M4A", "WAV") if f != same][:3]
            if popular:
                popular[0]["rec"] = True
    elif k == "image":
        needs["pillow"] = pillow_ok()
        fm = [_fmt(f) for f in IMAGE_FMTS if f != same]
        groups.append({"id": "image", "label": "Picture", "fmts": fm})
        popular = [_fmt(f) for f in ("JPG", "PNG", "WEBP", "PDF") if f != same][:3]
        if popular:
            popular[0]["rec"] = True
    elif k == "subs":
        groups.append({"id": "subs", "label": "Captions", "fmts": [_fmt(f) for f in SUB_FMTS if f != same]})
        popular = [_fmt(f) for f in ("SRT", "VTT", "TXT") if f != same]
    elif k == "doc":
        fam = doc_family(path)
        needs["office"] = bool(office())
        fm = [_fmt(f) for f in DOC_FMTS[fam] if f != same]
        groups.append({"id": "doc", "label": {"word": "Document", "sheet": "Spreadsheet", "slide": "Slides", "draw": "Picture"}[fam], "fmts": fm})
        popular = [_fmt(f) for f in (("PDF", "DOCX") if fam == "word" else ("PDF", "XLSX") if fam == "sheet" else ("PNG", "PDF") if fam == "draw" else ("PDF", "PPTX")) if f != same]
        if popular:
            popular[0]["rec"] = True
    elif k == "pdf":
        needs["pdfium"] = pdfium_ok()
        needs["office"] = bool(office())
        groups.append({"id": "image", "label": "Pictures of the pages", "fmts": [{"f": f, "d": PDF_LABEL[f]} for f in PDF_FMTS["image"]]})
        groups.append({"id": "doc", "label": "Text and documents", "fmts": [{"f": f, "d": PDF_LABEL[f]} for f in PDF_FMTS["doc"]]})
        popular = [{"f": "PNG", "d": PDF_LABEL["PNG"], "rec": True}, {"f": "DOCX", "d": PDF_LABEL["DOCX"]}, {"f": "TXT", "d": PDF_LABEL["TXT"]}]
    elif k == "archive":
        t = arc_type(path)
        needs["sevenzip"] = bool(sevenzip()) or t in ("zip", "tar")
        fm = [_fmt(f) for f in ARC_FMTS if f != same and not (t == "tar" and f in ("TAR", "TGZ") and same in ("TAR", "TGZ"))]
        groups.append({"id": "archive", "label": "Archive", "fmts": fm})
        popular = [dict(_fmt("FOLDER"), rec=True)] + [_fmt(f) for f in ("ZIP", "7Z") if f != same][:1]
    return {"kind": k, "groups": groups, "popular": popular, "needs": needs, "same": same}


def allowed(path, info):
    t = targets(path, info)
    return {f["f"] for g in t["groups"] for f in g["fmts"]}


def image_thumb(path, thumb_dir):
    """A small JPG of a picture for the page, cached like the video thumbnails. "" when it can't be made."""
    try:
        from PIL import Image
        st = os.stat(path)
        tid = hashlib.sha256(f"{os.path.abspath(path)}|{st.st_size}|{int(st.st_mtime)}".encode("utf-8", "replace")).hexdigest()[:24]
        dst = os.path.join(thumb_dir, tid + ".jpg")
        if not os.path.isfile(dst):
            os.makedirs(thumb_dir, exist_ok=True)
            with Image.open(path) as im:
                im.thumbnail((360, 360))
                _flat(im).save(dst, "JPEG", quality=82)
        return "og:" + tid
    except Exception:
        return ""


def image_info(path):
    from PIL import Image
    with Image.open(path) as im:
        return {"width": im.width, "height": im.height, "frames": getattr(im, "n_frames", 1)}


# ------------------------------------------------------------------ converters
def _flat(im, bg=(255, 255, 255)):
    """RGB copy; see-through parts become white (for JPG, BMP and PDF, which have no see-through)."""
    from PIL import Image
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")
        base = Image.new("RGB", im.size, bg)
        base.paste(im, mask=im.getchannel("A"))
        return base
    return im.convert("RGB")


QUAL = {"High": 95, "Balanced": 85, "Small": 70}


def _many(im, n, out, fmt, o, q, side):
    """A moving picture stays moving (GIF, WEBP), and a scan of many pages (TIFF) becomes a PDF with all of them."""
    from PIL import Image
    shots, times, seen = [], [], 0
    for i in range(n):
        im.seek(i)
        f = im.convert("RGBA")
        if o.get("rotate"):
            f = f.transpose({90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}[o["rotate"]])
        if o.get("gray"):
            f = f.convert("LA").convert("RGBA")
        if side and max(f.size) > side:
            f.thumbnail((side, side), Image.LANCZOS)
        seen += f.width * f.height
        if seen > 320_000_000:       # about 1.3 GB of memory: said before the computer stands still
            raise ValueError("This moving picture is too large. Choose a smaller size first.")
        shots.append(_flat(f) if fmt == "PDF" else f)
        times.append(max(20, int(im.info.get("duration") or 100)))
    if fmt == "PDF":
        shots[0].save(out, "PDF", resolution=150.0, save_all=True, append_images=shots[1:])
    elif fmt == "GIF":
        shots[0].save(out, "GIF", save_all=True, append_images=shots[1:], duration=times, loop=0, disposal=2)
    else:
        shots[0].save(out, "WEBP", save_all=True, append_images=shots[1:], duration=times, loop=0, quality=q, method=2)


def convert_image(src, out, fmt, o):
    """One picture to another type. o: quality (High/Balanced/Small), max_side (0 = keep the size)."""
    from PIL import Image, ImageOps
    q = o.get("q_num") or QUAL.get(o.get("quality"), 85)
    side = int(o.get("max_side") or 0)
    with Image.open(src) as im:
        n = min(getattr(im, "n_frames", 1) or 1, 1500)
        if n > 1 and fmt in (("GIF", "WEBP") if im.format in ("GIF", "WEBP", "PNG") else ("PDF",)):
            return _many(im, n, out, fmt, o, q, side)
        im = ImageOps.exif_transpose(im)
        if o.get("rotate"):
            im = im.convert("RGBA") if im.mode == "P" else im
            im = im.transpose({90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}[o["rotate"]])
        if o.get("gray"):
            im = im.convert("LA" if im.mode in ("RGBA", "LA", "P") else "L").convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB")
        if side and max(im.size) > side:
            im.thumbnail((side, side), Image.LANCZOS)
        if fmt == "JPG":
            _flat(im).save(out, "JPEG", quality=q, optimize=True, progressive=True)
        elif fmt == "PNG":
            (im if im.mode in ("RGB", "RGBA", "L", "LA", "P") else im.convert("RGBA")).save(out, "PNG")
        elif fmt == "WEBP":
            (im if im.mode in ("RGB", "RGBA") else im.convert("RGBA")).save(out, "WEBP", quality=q, method=4)
        elif fmt == "BMP":
            _flat(im).save(out, "BMP")
        elif fmt == "TIFF":
            (im if im.mode in ("RGB", "RGBA", "L") else im.convert("RGBA")).save(out, "TIFF", compression="tiff_lzw")
        elif fmt == "GIF":
            im.convert("RGBA").save(out, "GIF")
        elif fmt == "ICO":
            sq = im.convert("RGBA")
            s = max(sq.size)
            pad = Image.new("RGBA", (s, s), (0, 0, 0, 0))
            pad.paste(sq, ((s - sq.width) // 2, (s - sq.height) // 2))
            pad.save(out, "ICO", sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256) if n <= max(16, s)])
        elif fmt == "PDF":
            _flat(im).save(out, "PDF", resolution=150.0)
        else:
            raise ValueError("This picture type is not supported.")


def convert_subs(src, out, fmt):
    segs = media.normalize_segments(media.parse_subs(media.read_text(src)))
    if not segs:
        raise ValueError("No captions were found in that file.")
    body = {"SRT": media.to_srt, "VTT": media.to_vtt, "TXT": media.to_txt}.get(fmt)
    text = body(segs) if body else media.build_ass(segs, media.clean_style({}), 1920, 1080)
    with open(out, "w", encoding="utf-8") as f:
        f.write(text)


def convert_doc(src, out, fmt, cancelled):
    """Uses LibreOffice in the background (no window). It writes into a fresh temporary folder, so nothing is overwritten."""
    exe = office()
    if not exe:
        raise ValueError("Documents need LibreOffice, a free office app. Press Install LibreOffice on the Convert page, then try again.")
    want, ending = LO_FMT[fmt]
    tmp = tempfile.mkdtemp(prefix="grabhawk_doc_")
    try:
        prof = pathlib.Path(tmp, "profile").as_uri()   # its own settings folder, so it works while LibreOffice is open
        outdir = os.path.join(tmp, "out")
        os.makedirs(outdir)
        extra = ["--infilter=writer_pdf_import"] if src.lower().endswith(".pdf") else []   # a PDF opens as an editable document
        p = subprocess.Popen([exe, "--headless", "--norestore", "--nolockcheck", "--nodefault", f"-env:UserInstallation={prof}",  # nosec B603
                              *extra, "--convert-to", want, "--outdir", outdir, src], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NOWIN)
        for _ in range(6000):   # up to 10 minutes
            try:
                p.wait(timeout=0.1)
                break
            except subprocess.TimeoutExpired:
                if cancelled():
                    p.kill()
                    raise media.Cancelled()
        else:
            p.kill()
            raise ValueError("LibreOffice took too long with this file.")
        made = [os.path.join(outdir, f) for f in os.listdir(outdir) if f.lower().endswith(ending)]
        if not made:
            raise ValueError("LibreOffice could not convert this file. It may be damaged or protected with a password.")
        shutil.move(made[0], out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ PDF
def _pdf_open(src):
    import pypdfium2 as pdfium
    try:
        return pdfium.PdfDocument(src)
    except Exception as ex:  # noqa: BLE001 - pdfium says why in its own words
        if "password" in str(ex).lower() or "PDFIUM_ERR_PASSWORD" in str(ex):
            raise ValueError("This PDF is locked with a password. Open it, save a copy without the password, then try again.") from ex
        raise ValueError("This PDF can't be opened. It may be damaged.") from ex


def pdf_thumb(src, thumb_dir):
    """A small JPG of the first page, cached like the other thumbnails. "" when it can't be made."""
    try:
        st = os.stat(src)
        tid = hashlib.sha256(f"{os.path.abspath(src)}|{st.st_size}|{int(st.st_mtime)}".encode("utf-8", "replace")).hexdigest()[:24]
        dst = os.path.join(thumb_dir, tid + ".jpg")
        if not os.path.isfile(dst):
            os.makedirs(thumb_dir, exist_ok=True)
            doc = _pdf_open(src)
            try:
                page = doc[0]
                w, h = page.get_size()
                img = page.render(scale=360 / max(1.0, w, h)).to_pil()
                _flat(img).save(dst, "JPEG", quality=82)
                page.close()
            finally:
                doc.close()
        return "og:" + tid
    except Exception:  # noqa: BLE001 - a preview is only a nicety
        return ""


def pdf_pages(src):
    try:
        doc = _pdf_open(src)
        n = len(doc)
        doc.close()
        return n
    except Exception:  # noqa: BLE001
        return 0


def pdf_to_images(src, out_base, fmt, progress, cancelled, dpi=150, max_side=0, pages=""):
    """Every page as a picture. One page: out_base + .png. More pages: a folder out_base with page-001.png and so on.
    Returns the file or folder made."""
    doc = _pdf_open(src)
    try:
        n = len(doc)
        if n == 0:
            raise ValueError("This PDF has no pages.")
        if n > 2000:
            raise ValueError("This PDF has more than 2,000 pages. Split it first.")
        ext = ".jpg" if fmt == "JPG" else ".png"
        which = list(range(n))
        if str(pages or "").strip():
            from .tools import parse_pages
            which = parse_pages(pages, n)
        n = len(which)
        if n == 1:
            targets = [out_base + ext]
            made = out_base + ext
        else:
            os.makedirs(out_base, exist_ok=False)
            targets = [os.path.join(out_base, f"page-{i + 1:0{max(3, len(str(n)))}d}{ext}") for i in which] if len(set(which)) == n else [os.path.join(out_base, f"{k + 1:03d}{ext}") for k in range(n)]
            made = out_base
        for i in range(n):
            if cancelled():
                raise media.Cancelled()
            page = doc[which[i]]
            w, h = page.get_size()
            scale = min(dpi / 72.0, 9000 / max(1.0, w, h))   # never wider than 9,000 pixels
            if max_side:
                scale = min(scale, max_side / max(1.0, w, h))
            img = page.render(scale=scale).to_pil()
            if fmt == "JPG":
                _flat(img).save(targets[i], "JPEG", quality=90, optimize=True, progressive=True)
            else:
                img.save(targets[i], "PNG")
            page.close()
            progress((i + 1) / n, f"Page {i + 1} of {n}")
        return made
    finally:
        doc.close()


def pdf_to_text(src, out, progress, cancelled):
    doc = _pdf_open(src)
    try:
        n = len(doc)
        parts = []
        for i in range(n):
            if cancelled():
                raise media.Cancelled()
            page = doc[i]
            tp = page.get_textpage()
            parts.append(tp.get_text_range().replace("\r\n", "\n").replace("\r", "\n").strip())
            tp.close()
            page.close()
            progress((i + 1) / max(1, n), f"Page {i + 1} of {n}")
        text = "\n\n".join(p for p in parts if p)
        if not text.strip():
            raise ValueError("This PDF has no text inside, only pictures of pages (a scan). Use 'Read a scan' under Quick tools on the Convert page.")
        with open(out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    finally:
        doc.close()


# ------------------------------------------------------------------ archives
def _inside(base, name):
    tgt = os.path.realpath(os.path.join(base, name))
    return tgt == base or tgt.startswith(base + os.sep)


def unpack(src, dest, cancelled):
    """Unpacks an archive into the empty folder dest, refusing paths that would leave it, links, and archives that
    would grow beyond MAX_UNPACKED or MAX_MEMBERS."""
    import tarfile
    import zipfile
    base = os.path.realpath(dest)
    t = arc_type(src)
    if t == "zip":
        with zipfile.ZipFile(src) as z:
            infos = z.infolist()
            if len(infos) > MAX_MEMBERS or sum(i.file_size for i in infos) > MAX_UNPACKED:
                raise ValueError("This archive is too large to unpack safely.")
            for i in infos:
                if cancelled():
                    raise media.Cancelled()
                name = i.filename.replace("\\", "/")
                if not name or name.startswith("/") or ".." in name.split("/") or ":" in name or not _inside(base, name):
                    continue
                if i.is_dir():
                    os.makedirs(os.path.join(base, name), exist_ok=True)
                    continue
                if (i.external_attr >> 16) & 0o170000 == 0o120000:   # a link
                    continue
                os.makedirs(os.path.dirname(os.path.join(base, name)), exist_ok=True)
                with z.open(i) as fi, open(os.path.join(base, name), "wb") as fo:
                    shutil.copyfileobj(fi, fo, 1024 * 1024)
        return
    if t == "tar":
        with tarfile.open(src) as tf:
            ms = tf.getmembers()
            if len(ms) > MAX_MEMBERS or sum(m.size for m in ms) > MAX_UNPACKED:
                raise ValueError("This archive is too large to unpack safely.")
            keep = [m for m in ms if (m.isfile() or m.isdir()) and not m.name.startswith("/") and ".." not in m.name.split("/") and _inside(base, m.name)]
            for m in keep:
                if cancelled():
                    raise media.Cancelled()
                if hasattr(tarfile, "data_filter"):
                    tf.extract(m, base, filter="data")
                else:
                    tf.extract(m, base)  # nosec B202 - members checked above: plain files and folders inside dest only
        return
    exe = sevenzip()
    if not exe:
        raise ValueError(f"{t.upper()} archives need 7-Zip, a free app. Press Install 7-Zip on the Convert page, then try again.")
    _run7z([exe, "x", "-y", f"-o{base}", "--", src], cancelled)
    for root, dirs, files in os.walk(base):   # 7-Zip already refuses paths outside; this double-checks and drops links
        for n in dirs + files:
            p = os.path.join(root, n)
            if os.path.islink(p) or not _inside(base, os.path.relpath(p, base)):
                try:
                    os.remove(p) if not os.path.isdir(p) or os.path.islink(p) else shutil.rmtree(p)
                except OSError:
                    pass


def _run7z(cmd, cancelled):
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=NOWIN)  # nosec B603 - fixed 7-Zip command
    for _ in range(36000):   # up to an hour
        try:
            p.wait(timeout=0.1)
            break
        except subprocess.TimeoutExpired:
            if cancelled():
                p.kill()
                raise media.Cancelled()
    else:
        p.kill()
        raise ValueError("7-Zip took too long with this archive.")
    if p.returncode not in (0, 1):   # 1 = warnings only
        err = (p.stderr.read() or b"").decode("utf-8", "replace") if p.stderr else ""
        if "password" in err.lower() or "Wrong password" in err:
            raise ValueError("This archive is locked with a password.")
        raise ValueError("7-Zip could not open this archive. It may be damaged or locked with a password.")


def pack(folder, out, fmt, cancelled):
    """Packs everything inside folder into out (ZIP, TGZ, TAR or 7Z)."""
    import tarfile
    import zipfile
    if fmt == "ZIP":
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for root, dirs, files in os.walk(folder):
                for n in sorted(files):
                    if cancelled():
                        raise media.Cancelled()
                    p = os.path.join(root, n)
                    if not os.path.islink(p):
                        z.write(p, os.path.relpath(p, folder))
        return
    if fmt in ("TGZ", "TAR"):
        with tarfile.open(out, "w:gz" if fmt == "TGZ" else "w") as tf:
            for n in sorted(os.listdir(folder)):
                if cancelled():
                    raise media.Cancelled()
                tf.add(os.path.join(folder, n), n, recursive=True, filter=lambda ti: None if ti.issym() or ti.islnk() else ti)
        return
    if fmt == "7Z":
        exe = sevenzip()
        if not exe:
            raise ValueError("7Z archives need 7-Zip, a free app. Press Install 7-Zip on the Convert page, then try again.")
        _run7z([exe, "a", "-t7z", "-mx=7", "-y", out, os.path.join(folder, "*")], cancelled)
        return
    raise ValueError("This archive type is not supported.")
