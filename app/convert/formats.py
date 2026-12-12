"""What a file can become, and the converters that are not FFmpeg.

Every kind of file OmniGrab can change:
  video     -> other video types, GIF, audio, or one picture from it   (FFmpeg, core/media.py)
  audio     -> other audio types                                      (FFmpeg)
  picture   -> JPG, PNG, WEBP, BMP, TIFF, GIF, ICO, PDF               (Pillow)
  captions  -> SRT, VTT, ASS, TXT                                     (core/media.py)
  documents -> PDF, Word, OpenDocument, RTF, TXT, HTML, Excel, CSV, PowerPoint
               (LibreOffice, a free office app; only when it is installed, OmniGrab offers to install it)
Anything else gets a clear "not supported yet" instead of a broken file.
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

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".jfif", ".webp", ".bmp", ".gif", ".tif", ".tiff", ".ico", ".tga", ".ppm", ".pgm", ".pbm", ".dib", ".avif"}
SUB_EXT = {".srt", ".vtt"}
WORD_EXT = {".doc", ".docx", ".odt", ".rtf", ".txt", ".html", ".htm", ".wpd", ".pages"}
SHEET_EXT = {".xls", ".xlsx", ".ods", ".csv", ".tsv"}
SLIDE_EXT = {".ppt", ".pptx", ".odp", ".key"}
DOC_EXT = WORD_EXT | SHEET_EXT | SLIDE_EXT
NOT_YET = {".pdf": "PDF files can't be turned back into other files yet. To make a PDF, convert a document or picture to PDF.",
           ".zip": "Archives (ZIP, RAR, 7Z) are not converted. Open them with your archive app first.",
           ".rar": "Archives (ZIP, RAR, 7Z) are not converted. Open them with your archive app first.",
           ".7z": "Archives (ZIP, RAR, 7Z) are not converted. Open them with your archive app first.",
           ".exe": "Programs can't be converted.", ".msi": "Programs can't be converted.",
           ".heic": "HEIC photos are not supported yet. Most phones can save photos as JPG instead."}

IMAGE_FMTS = ("JPG", "PNG", "WEBP", "BMP", "TIFF", "GIF", "ICO", "PDF")
SUB_FMTS = ("SRT", "VTT", "ASS", "TXT")
LO_FMT = {   # what we ask LibreOffice for, and the file ending it writes
    "PDF": ("pdf", ".pdf"), "DOCX": ("docx", ".docx"), "ODT": ("odt", ".odt"), "RTF": ("rtf", ".rtf"),
    "TXT": ("txt:Text (encoded):UTF8", ".txt"), "HTML": ("html", ".html"), "XLSX": ("xlsx", ".xlsx"), "ODS": ("ods", ".ods"),
    "CSV": ("csv", ".csv"), "PPTX": ("pptx", ".pptx"), "ODP": ("odp", ".odp")}
DOC_FMTS = {"word": ("PDF", "DOCX", "ODT", "RTF", "TXT", "HTML"), "sheet": ("PDF", "XLSX", "ODS", "CSV", "HTML"), "slide": ("PDF", "PPTX", "ODP")}

ALL_EXT = media.VIDEO_EXT | media.AUDIO_EXT | IMAGE_EXT | SUB_EXT | DOC_EXT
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
}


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
    return ""


def doc_family(path):
    ext = os.path.splitext(str(path))[1].lower()
    return "sheet" if ext in SHEET_EXT else "slide" if ext in SLIDE_EXT else "word"


def clean_path(path):
    """A file the person chose: real, readable, not in a system folder, and a kind OmniGrab can convert."""
    p = str(path if path is not None else "").strip().strip('"')
    ext = os.path.splitext(p)[1].lower()
    if ext in NOT_YET:
        raise sec.ValidationError(NOT_YET[ext])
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
    same = {"jpeg": "JPG", "jfif": "JPG", "tif": "TIFF", "htm": "HTML", "aif": "AIFF"}.get(ext, ext.upper())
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
            popular.append({"f": "GIF", "d": "Short moving picture, first 30 seconds"})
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
        groups.append({"id": "doc", "label": {"word": "Document", "sheet": "Spreadsheet", "slide": "Slides"}[fam], "fmts": fm})
        popular = [_fmt(f) for f in (("PDF", "DOCX") if fam == "word" else ("PDF", "XLSX") if fam == "sheet" else ("PDF", "PPTX")) if f != same]
        if popular:
            popular[0]["rec"] = True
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


def convert_image(src, out, fmt, o):
    """One picture to another type. o: quality (High/Balanced/Small), max_side (0 = keep the size)."""
    from PIL import Image, ImageOps
    q = QUAL.get(o.get("quality"), 85)
    side = int(o.get("max_side") or 0)
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)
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
    with open(src, "r", encoding="utf-8-sig", errors="replace") as f:
        segs = media.normalize_segments(media.parse_subs(f.read()))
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
    tmp = tempfile.mkdtemp(prefix="omnigrab_doc_")
    try:
        prof = pathlib.Path(tmp, "profile").as_uri()   # its own settings folder, so it works while LibreOffice is open
        outdir = os.path.join(tmp, "out")
        os.makedirs(outdir)
        p = subprocess.Popen([exe, "--headless", "--norestore", "--nolockcheck", "--nodefault", f"-env:UserInstallation={prof}",  # nosec B603
                              "--convert-to", want, "--outdir", outdir, src], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NOWIN)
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
