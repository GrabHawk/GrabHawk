"""Reads the words in a scan: a PDF made of pictures, or a photo of a paper. The words come out as a text file, or as a PDF
that looks the same but can be searched and copied from.

Tesseract (free, Apache License 2.0) does the reading, on this computer. It is installed once, like FFmpeg; the small language
files (1 to 4 MB each) come from its own project on GitHub and are checked against a SHA-256 before use."""
import hashlib
import os
import shutil
import subprocess  # nosec B404 - only Tesseract, with fixed arguments and file names of our own
import sys
import tempfile
import urllib.request

from core import media
from . import formats as fm

WIN = os.name == "nt"
DATA = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/"
FILES = {  # name: (address, sha256)
    "eng.traineddata": (DATA + "eng.traineddata", "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"),
    "urd.traineddata": (DATA + "urd.traineddata", "62e8250ce2a994106e313a82e26a516a39e2cf159d0ce3c5b5008387fd0d555f"),
    "ara.traineddata": (DATA + "ara.traineddata", "e3206d3dc87fd50c24a0fb9f01838615911d25168f4e64415244b67d2bb3e729"),
    "hin.traineddata": (DATA + "hin.traineddata", "4c73ffc59d497c186b19d1e90f5d721d678ea6b2e277b719bee4e2af12271825"),
    "pdf.ttf": ("https://raw.githubusercontent.com/tesseract-ocr/tesseract/5.5.0/tessdata/pdf.ttf",
                "c7845420925a23d88ed830a63957b8af85a66a8daf8d9fc90e843673b2ef1a59"),
}
LANGS = {"eng": ("eng",), "urd": ("urd", "eng"), "ara": ("ara", "eng"), "hin": ("hin", "eng")}
MAX_PAGES = 400


def program():
    """Full path of Tesseract, or "" when it is not installed."""
    cands = []
    if WIN:
        for env in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            base = os.environ.get(env, "")
            if base:
                cands += [os.path.join(base, "Tesseract-OCR", "tesseract.exe"), os.path.join(base, "Programs", "Tesseract-OCR", "tesseract.exe")]
    elif sys.platform == "darwin":
        cands += ["/opt/homebrew/bin/tesseract", "/usr/local/bin/tesseract"]
    w = shutil.which("tesseract")
    if w:
        cands.append(w)
    return next((c for c in cands if os.path.isfile(c)), "")


def _data(folder, names):
    """The language files, downloaded once."""
    os.makedirs(folder, exist_ok=True)
    for n in names:
        p = os.path.join(folder, n)
        url, sha = FILES[n]
        if os.path.isfile(p):
            with open(p, "rb") as f:
                if hashlib.sha256(f.read()).hexdigest() == sha:
                    continue
        try:
            # Fixed https addresses on GitHub (see FILES), never something a person typed.
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "GrabHawk"}), timeout=60) as r:  # nosec B310
                body = r.read(40_000_000)
        except OSError as e:
            raise ValueError("The language file for reading scans could not be downloaded. Check your internet connection and try again.") from e
        if hashlib.sha256(body).hexdigest() != sha:
            raise ValueError("The language file for reading scans was damaged on the way. Try again.")
        with open(p + ".part", "wb") as f:
            f.write(body)
        os.replace(p + ".part", p)


def _pictures(src, tmp, progress, cancelled):
    """The pages as pictures, one at a time: [(number, how many, file name)]."""
    from PIL import Image, ImageOps
    if fm.kind_of(src) == "image":
        with Image.open(src) as im:
            im = fm._flat(ImageOps.exif_transpose(im))
            big = max(im.size)
            if big < 1600:                       # small letters are read much better a little larger
                im = im.resize((im.width * 1600 // big, im.height * 1600 // big), Image.LANCZOS)
            im.thumbnail((5000, 5000))
            im.save(os.path.join(tmp, "p.png"), dpi=(300, 300))
        yield 0, 1, "p.png"
        return
    doc = fm._pdf_open(src)
    try:
        n = len(doc)
        if n > MAX_PAGES:
            raise ValueError(f"This PDF has more than {MAX_PAGES} pages. Split it first with Pick pages.")
        for i in range(n):
            if cancelled():
                raise media.Cancelled()
            page = doc[i]
            w, h = page.get_size()
            scale = min(300 / 72, 5000 / max(w, h, 1))
            fm._flat(page.render(scale=scale).to_pil()).save(os.path.join(tmp, "p.png"), dpi=(round(72 * scale),) * 2)
            page.close()
            yield i, n, "p.png"
    finally:
        doc.close()


def read(src, out, lang, data_dir, progress, cancelled):
    """out ends in .txt or .pdf."""
    exe = program()
    if not exe:
        raise ValueError("Reading scans needs Tesseract, a free app. Press Install Tesseract in this tool, then try again.")
    langs = LANGS.get(lang, LANGS["eng"])
    names = [x + ".traineddata" for x in langs] + ["pdf.ttf"]
    progress(0.02, "Getting ready")
    _data(data_dir, names)
    tmp = tempfile.mkdtemp(prefix="grabhawk_ocr_")
    as_pdf, texts, pages = out.lower().endswith(".pdf"), [], []
    try:
        for n in names:                          # next to the pages, so no path with special letters reaches the program
            shutil.copyfile(os.path.join(data_dir, n), os.path.join(tmp, n))
        for i, n, pic in _pictures(src, tmp, progress, cancelled):
            progress(0.05 + 0.9 * i / n, f"Page {i + 1} of {n}")
            p = subprocess.Popen([exe, pic, f"o{i}", "-l", "+".join(langs), "--tessdata-dir", ".", "-c", f"tessedit_create_{'pdf' if as_pdf else 'txt'}=1"],  # nosec B603
                                 cwd=tmp, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=0x08000000 if WIN else 0)
            while True:
                try:
                    _o, err = p.communicate(timeout=0.5)
                    break
                except subprocess.TimeoutExpired:
                    if cancelled():
                        p.kill()
                        p.communicate()
                        raise media.Cancelled()
            made = os.path.join(tmp, f"o{i}." + ("pdf" if as_pdf else "txt"))
            if p.returncode or not os.path.isfile(made):
                raise RuntimeError("Tesseract could not read this page: " + (err or b"").decode("utf-8", "replace")[-200:])
            if as_pdf:
                pages.append(made)
            else:
                with open(made, encoding="utf-8", errors="replace") as f:
                    texts.append(f.read().replace("\f", "").strip())
        if as_pdf:
            from . import tools
            tools.join_pdf(pages, out, lambda f, s="": progress(0.95 + 0.05 * f, "Putting the pages together"), cancelled)
        else:
            text = "\n\n".join(t for t in texts if t)
            if not text.strip():
                raise ValueError("No words were found in it. Is the picture sharp, and is the right language chosen?")
            with open(out, "w", encoding="utf-8") as f:
                f.write(text + "\n")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
