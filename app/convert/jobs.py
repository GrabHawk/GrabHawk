"""Converting files: video, audio, pictures, caption files and documents. Part of OmniGrab's job queue.

convert/formats.py decides what each file can become; this file puts the work on the queue and runs it."""
from core.app import *  # noqa: F401,F403 - the shared settings, helpers and tools of OmniGrab
from convert import formats as fm

fm.set_forbidden(EXTRA_FORBIDDEN)


class ConvertJobs:
    def convert_info(self, path):
        """Looks at one file and says what it can become (for the Convert page and the right-click menu)."""
        p = fm.clean_path(path)
        k = fm.kind_of(p)
        info = {"duration": 0, "size": os.path.getsize(p), "has_video": False, "has_audio": False, "width": 0, "height": 0}
        if k in ("video", "audio"):
            info = media.probe(p) if media.tool("ffprobe") else dict(info, has_video=k == "video", has_audio=True)
            if not info.get("size"):
                info["size"] = os.path.getsize(p)
        t = fm.targets(p, info)
        thumb, extra = "", {}
        if k == "video" and info.get("has_video"):
            thumb = self.local_thumb(p)
        elif k == "image":
            thumb = fm.image_thumb(p, THUMB_DIR)
            try:
                extra = fm.image_info(p)
            except Exception:
                extra = {}
            if p.lower().endswith(".gif") and extra.get("frames", 1) > 1 and media.tool("ffmpeg"):
                t["groups"].append({"id": "video", "label": "Video", "fmts": [fm._fmt("MP4"), fm._fmt("WEBM")]})
        elif k == "pdf":
            extra = {"pages": fm.pdf_pages(p)}
            thumb = fm.pdf_thumb(p, THUMB_DIR)
        return {"name": os.path.basename(p), "path": p, "kind": k, "family": fm.doc_family(p) if k == "doc" else "",
                "size": info.get("size") or os.path.getsize(p), "duration": info.get("duration") or 0,
                "width": info.get("width") or extra.get("width") or 0, "height": info.get("height") or extra.get("height") or 0,
                "has_video": bool(info.get("has_video")), "has_audio": bool(info.get("has_audio")),
                "vcodec": info.get("vcodec", ""), "acodec": info.get("acodec", ""), "thumb": thumb, "pages": extra.get("pages", 0), **t}

    def add_convert(self, files, opts):
        if not isinstance(files, list) or not files:
            raise ValueError("Choose at least one file.")
        if len(files) > 50:
            raise ValueError("Please convert at most 50 files at a time.")
        self._need_room(len(files))
        o = opts if isinstance(opts, dict) else {}
        c = media.clean_convert_opts(o)
        fmt = str(o.get("fmt", "MP4")).upper()[:6]
        c["fmt"] = fmt
        c["max_side"] = max(0, min(10000, int(o.get("max_side") or 0))) if str(o.get("max_side") or "0").isdigit() else 0
        paths = list(dict.fromkeys(fm.clean_path(f) for f in files))
        chosen = None if c["same_folder"] else sec.clean_folder(o.get("folder") or self.settings["folder"], EXTRA_FORBIDDEN)
        made = []
        for p in paths:
            k = fm.kind_of(p)
            if k in ("video", "audio") or (k == "image" and fmt in ("MP4", "WEBM") and p.lower().endswith(".gif")):
                job = "convert"
                if fmt not in media.ALL_FMTS:
                    raise ValueError(f"{os.path.basename(p)} can't become {fmt}.")
            elif k == "image":
                job = "convert_img"
                if fmt not in fm.IMAGE_FMTS:
                    raise ValueError(f"{os.path.basename(p)} can't become {fmt}.")
                if p.lower().endswith((".heic", ".heif")) and not fm.HEIF:
                    raise ValueError("The HEIC photo reader is missing. Download OmniGrab again.")
            elif k == "pdf":
                if fmt in fm.PDF_FMTS["image"] + ("TXT",):
                    job = "convert_pdf"
                    if not fm.pdfium_ok():
                        raise ValueError("The PDF reader is missing. Download OmniGrab again.")
                elif fmt in ("DOCX", "ODT"):
                    job = "convert_doc"
                    if not fm.office():
                        raise ValueError("Turning a PDF into Word needs LibreOffice, a free office app. Press Install LibreOffice on the Convert page, then try again.")
                else:
                    raise ValueError(f"{os.path.basename(p)} can't become {fmt}.")
            elif k == "archive":
                job = "convert_arc"
                if fmt not in fm.ARC_FMTS:
                    raise ValueError(f"{os.path.basename(p)} can't become {fmt}.")
                if (fmt == "7Z" or fm.arc_type(p) not in ("zip", "tar")) and not fm.sevenzip():
                    raise ValueError("7Z and RAR archives need 7-Zip, a free app. Press Install 7-Zip on the Convert page, then try again.")
            elif k == "subs":
                job = "convert_sub"
                if fmt not in fm.SUB_FMTS:
                    raise ValueError(f"{os.path.basename(p)} can't become {fmt}.")
            elif k == "doc":
                job = "convert_doc"
                if fmt not in fm.DOC_FMTS[fm.doc_family(p)]:
                    raise ValueError(f"{os.path.basename(p)} can't become {fmt}.")
                if not fm.office():
                    raise ValueError("Documents need LibreOffice, a free office app. Press Install LibreOffice on the Convert page, then try again.")
            else:
                raise ValueError("OmniGrab can't convert this kind of file yet.")
            fol = chosen or os.path.dirname(p)
            try:
                fol = sec.clean_folder(fol, EXTRA_FORBIDDEN)
            except sec.ValidationError:
                fol = self.settings["folder"]
            made.append(self._local(p, {"kind": "Convert", "fmt": fmt, "quality": c["res"] if job == "convert" else "", "folder": fol, "conv": c},
                                    job, os.path.basename(p)))
        with self.lock:
            self.tasks.extend(made)
        for t in made:
            if not t.thumb:
                threading.Thread(target=lambda x=t: setattr(x, "thumb", x.thumb or self.local_thumb(x.src) or
                                                            (fm.image_thumb(x.src, THUMB_DIR) if fm.kind_of(x.src) == "image" else fm.pdf_thumb(x.src, THUMB_DIR) if fm.kind_of(x.src) == "pdf" else "")), daemon=True).start()
        return {"added": len(made)}

    def _target(self, t, ext):
        o = t.opts
        os.makedirs(o["folder"], exist_ok=True)
        if shutil.disk_usage(o["folder"]).free < 50 * 1048576:
            raise ValueError("Not enough free disk space in this folder.")
        return media.unique_path(o["folder"], media.safe_stem(t.src), " (converted)", ext)

    def run_convert(self, t):
        o, c = t.opts, t.opts["conv"]
        ff = self._ready(t, "Reading the file")
        info = media.probe(t.src)
        if c["fmt"] in media.VIDEO_FMTS + ("GIF",) + media.FRAME_FMTS and not info.get("has_video"):
            raise ValueError("This file has no video. Choose an audio format.")
        if c["fmt"] in media.AUDIO_FMTS and not info.get("has_audio"):
            raise ValueError("This file has no sound, so it cannot become an audio file.")
        os.makedirs(o["folder"], exist_ok=True)
        if shutil.disk_usage(o["folder"]).free < 200 * 1048576:
            raise ValueError("Not enough free disk space in this folder.")
        out = media.unique_path(o["folder"], media.safe_stem(t.src), " (converted)", media.EXT.get(c["fmt"], "." + c["fmt"].lower()))
        try:
            media.run_ffmpeg(media.build_convert(ff, t.src, out, c, info), info.get("duration") or 0, self._prog(t, f"Converting to {c['fmt']}"), lambda: t.cancel)
        except BaseException:
            if os.path.exists(out):
                os.remove(out)
            raise
        self._finish_local(t, out)

    def run_convert_img(self, t):
        c = t.opts["conv"]
        if not fm.pillow_ok():
            raise ValueError("The picture converter is missing. Download OmniGrab again.")
        t.status, t.detail, t.progress = "Downloading", f"Converting to {c['fmt']}", 0.3
        if os.path.getsize(t.src) > fm.MAX_IMAGE:
            raise ValueError("That picture is too large.")
        out = self._target(t, {"JPG": ".jpg", "TIFF": ".tiff"}.get(c["fmt"], "." + c["fmt"].lower()))
        try:
            fm.convert_image(t.src, out, c["fmt"], c)
        except BaseException as ex:
            if os.path.exists(out):
                os.remove(out)
            if type(ex).__name__ in ("UnidentifiedImageError", "DecompressionBombError"):
                raise ValueError("This picture can't be opened. It may be damaged, or too large.")
            raise
        self._finish_local(t, out)

    def run_convert_sub(self, t):
        c = t.opts["conv"]
        t.status, t.detail, t.progress = "Downloading", f"Converting to {c['fmt']}", 0.5
        if os.path.getsize(t.src) > 5_000_000:
            raise ValueError("That caption file is too large.")
        out = self._target(t, "." + c["fmt"].lower())
        fm.convert_subs(t.src, out, c["fmt"])
        self._finish_local(t, out)

    def run_convert_doc(self, t):
        c = t.opts["conv"]
        if os.path.getsize(t.src) > fm.MAX_DOC:
            raise ValueError("That document is too large.")
        t.status, t.detail, t.progress = "Downloading", f"Converting to {c['fmt']} with LibreOffice", 0.2
        out = self._target(t, fm.LO_FMT[c["fmt"]][1])
        try:
            fm.convert_doc(t.src, out, c["fmt"], lambda: t.cancel)
        except BaseException:
            if os.path.exists(out):
                os.remove(out)
            raise
        self._finish_local(t, out)

    def run_convert_pdf(self, t):
        c = t.opts["conv"]
        if os.path.getsize(t.src) > fm.MAX_DOC:
            raise ValueError("That PDF is too large.")
        t.status, t.detail, t.progress = "Downloading", f"Converting to {c['fmt']}", 0.05
        prog = self._prog(t, f"Converting to {c['fmt']}")
        if c["fmt"] == "TXT":
            out = self._target(t, ".txt")
            try:
                fm.pdf_to_text(t.src, out, prog, lambda: t.cancel)
            except BaseException:
                if os.path.exists(out):
                    os.remove(out)
                raise
            return self._finish_local(t, out)
        o = t.opts
        os.makedirs(o["folder"], exist_ok=True)
        if shutil.disk_usage(o["folder"]).free < 200 * 1048576:
            raise ValueError("Not enough free disk space in this folder.")
        ext = ".jpg" if c["fmt"] == "JPG" else ".png"
        stem, n = media.safe_stem(t.src), 2
        base = os.path.join(o["folder"], f"{stem} (pages)")
        while os.path.exists(base) or os.path.exists(base + ext):   # free as a folder (many pages) and as a file (one page)
            base = os.path.join(o["folder"], f"{stem} (pages {n})")
            n += 1
        made = ""
        try:
            made = fm.pdf_to_images(t.src, base, c["fmt"], prog, lambda: t.cancel, max_side=int(c.get("max_side") or 0))
        except BaseException:
            for p in (base, base + ext):
                if os.path.isdir(p):
                    shutil.rmtree(p, ignore_errors=True)
                elif os.path.exists(p):
                    os.remove(p)
            raise
        self._finish_local(t, made)

    def run_convert_arc(self, t):
        import tempfile
        c, o = t.opts["conv"], t.opts
        if os.path.getsize(t.src) > fm.MAX_ARC:
            raise ValueError("That archive is too large.")
        os.makedirs(o["folder"], exist_ok=True)
        need = os.path.getsize(t.src) * 3 + 200 * 1048576
        if shutil.disk_usage(o["folder"]).free < need:
            raise ValueError("Not enough free disk space in this folder.")
        t.status, t.detail, t.progress = "Downloading", "Unpacking", 0.15
        stem = media.safe_stem(t.src)
        for suf in (".tar",):   # name.tar.gz -> name
            if stem.lower().endswith(suf):
                stem = stem[: -len(suf)]
        tmp = tempfile.mkdtemp(prefix="omnigrab_arc_", dir=o["folder"])
        try:
            inner = os.path.join(tmp, "x")
            os.makedirs(inner)
            fm.unpack(t.src, inner, lambda: t.cancel)
            only = os.listdir(inner)
            if len(only) == 1 and os.path.isdir(os.path.join(inner, only[0])):   # everything sits in one folder: use that one
                inner = os.path.join(inner, only[0])
            if c["fmt"] == "FOLDER":
                dest = os.path.join(o["folder"], stem)
                n = 2
                while os.path.exists(dest):
                    dest = os.path.join(o["folder"], f"{stem} ({n})")
                    n += 1
                os.replace(inner, dest)
                return self._finish_local(t, dest)
            t.detail, t.progress = f"Packing as {c['fmt']}", 0.6
            ext = {"ZIP": ".zip", "TGZ": ".tar.gz", "TAR": ".tar", "7Z": ".7z"}[c["fmt"]]
            out = media.unique_path(o["folder"], stem, " (converted)", ext)
            try:
                fm.pack(inner, out, c["fmt"], lambda: t.cancel)
            except BaseException:
                if os.path.exists(out):
                    os.remove(out)
                raise
            self._finish_local(t, out)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
