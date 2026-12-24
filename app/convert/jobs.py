"""Converting files: video, audio, pictures, caption files and documents. Part of GrabHawk's job queue.

convert/formats.py decides what each file can become; this file puts the work on the queue and runs it."""
from core.app import *  # noqa: F401,F403 - the shared settings, helpers and tools of GrabHawk
from convert import formats as fm
from convert import mark, ocr, tools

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

    def add_convert_items(self, items):
        """Many files at once, each with its own type and options: [{"path", "opts"}]. Nothing starts if one of them is wrong."""
        if not isinstance(items, list) or not items:
            raise ValueError("Choose at least one file.")
        if len(items) > 50:
            raise ValueError("Please convert at most 50 files at a time.")
        self._need_room(len(items))
        made = []
        for x in items:
            if not isinstance(x, dict):
                raise ValueError("Choose at least one file.")
            made += self.add_convert([x.get("path")], x.get("opts"), queue=False)
        return self._start_made(made)

    def add_convert(self, files, opts, queue=True):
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
                    raise ValueError("The HEIC photo reader is missing. Download GrabHawk again.")
            elif k == "pdf":
                if fmt in fm.PDF_FMTS["image"] + ("TXT",):
                    job = "convert_pdf"
                    if not fm.pdfium_ok():
                        raise ValueError("The PDF reader is missing. Download GrabHawk again.")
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
                raise ValueError("GrabHawk can't convert this kind of file yet.")
            fol = chosen or os.path.dirname(p)
            try:
                fol = sec.clean_folder(fol, EXTRA_FORBIDDEN)
            except sec.ValidationError:
                fol = self.settings["folder"]
            made.append(self._local(p, {"kind": "Convert", "fmt": fmt, "quality": c["res"] if job == "convert" else "", "folder": fol, "conv": c},
                                    job, os.path.basename(p)))
            made[-1].req = ("convert", {**{str(k)[:30]: v for k, v in o.items() if isinstance(v, (str, int, float, bool)) and len(str(v)) <= 300}, "path": p})
        return self._start_made(made) if queue else made

    def add_tool(self, d, queue=True):
        """One of the small tools: {"tool", "files", "level", "pages", "url", "long", "folder", "same_folder"}."""
        name = str(d.get("tool") or "")
        if name not in tools.TOOLS:
            raise ValueError("That tool is not there.")
        kinds, least, _, _ = tools.TOOLS[name]
        o = {"tool": name, "level": d.get("level") if d.get("level") in ("High", "Balanced", "Small") else "Balanced",
             "pages": re.sub(r"[^0-9,\- ]", "", str(d.get("pages") or ""))[:200], "long": bool(d.get("long")), "url": ""}
        files = []
        if name.startswith("web_"):
            url = str(d.get("url") or "").strip()
            o["url"] = sec.clean_url(url if "://" in url else "https://" + url)
        else:
            files = list(dict.fromkeys(fm.clean_path(f) for f in (d.get("files") if isinstance(d.get("files"), list) else [])[:200]))
            for f in files:
                if kinds and fm.kind_of(f) not in kinds:
                    raise ValueError(f"{os.path.basename(f)} is not the right kind of file for this tool.")
            if len(files) < least:
                raise ValueError("Choose at least two files." if least > 1 else "Choose at least one file.")
        if name == "pages_pdf":
            for f in files:
                tools.parse_pages(o["pages"], max(1, fm.pdf_pages(f)))
        if name == "join_videos" and len(files) > 20:
            raise ValueError("Join at most 20 videos at a time.")
        if name == "scan_text":
            o.update(lang=d.get("lang") if d.get("lang") in ocr.LANGS else "eng", txt=bool(d.get("txt")))
            if not ocr.program():
                raise ValueError("Reading scans needs Tesseract, a free app. Press Install Tesseract in this tool, then try again.")
        if name == "watermark":
            o.update(text=sec.clean_text(d.get("text"), 60), spot=d.get("spot") if d.get("spot") in mark.SPOTS else "br", logo="",
                     see=max(10, min(100, int(d.get("see") or 60) if str(d.get("see") or 60).isdigit() else 60)))
            if d.get("logo"):
                o["logo"] = fm.clean_path(d["logo"])
                if fm.kind_of(o["logo"]) != "image":
                    raise ValueError("The logo has to be a picture.")
            if not o["text"] and not o["logo"]:
                raise ValueError("Write the words of the watermark, or choose a logo.")
        groups = [[f] for f in files] if name in tools.ONE_EACH else [files]
        self._need_room(len(groups))
        folder = None if d.get("same_folder") and files else sec.clean_folder(d.get("folder") or self.settings["folder"], EXTRA_FORBIDDEN)
        made = []
        for g in groups:
            fol = folder or os.path.dirname(g[0])
            try:
                fol = sec.clean_folder(fol, EXTRA_FORBIDDEN)
            except sec.ValidationError:
                fol = self.settings["folder"]
            title = o["url"] or (os.path.basename(g[0]) + (f" + {len(g) - 1}" if len(g) > 1 else ""))
            fmt = {"small_pics": "", "zip": "ZIP", "join_videos": "MP4", "web_png": "PNG", "watermark": "", "scan_text": "TXT" if o.get("txt") else "PDF"}.get(name, "PDF")
            t = self._local(g[0] if g else o["url"], {"kind": "Tool", "fmt": fmt or os.path.splitext(g[0])[1].lstrip(".").upper(), "quality": "", "folder": fol, "tool": dict(o, files=g)}, "tool", title)
            t.req = ("tool", dict(o, files=g))
            made.append(t)
        return self._start_made(made) if queue else made

    def run_tool(self, t):
        o, name = t.opts["tool"], t.opts["tool"]["tool"]
        g, prog, stop = o["files"], self._prog(t, "Working"), lambda: t.cancel
        t.status, t.detail, t.progress = "Downloading", "Working", 0.05
        os.makedirs(t.opts["folder"], exist_ok=True)
        if shutil.disk_usage(t.opts["folder"]).free < 200 * 1048576:
            raise ValueError("Not enough free disk space in this folder.")
        _, _, ext, label = tools.TOOLS[name]
        stem, suf = (media.safe_stem(g[0]), {"small_pdf": " (small)", "small_pics": " (small)", "pages_pdf": " (pages)", "scan_text": " (text)", "watermark": " (watermark)"}[name]) if name in tools.ONE_EACH else (label, "")
        if name.startswith("web_"):
            stem = media.safe_stem(re.sub(r"^www\.", "", re.sub(r"^https?://", "", o["url"])).split("/")[0].split(":")[0] + ".x") or label
        if name == "small_pics":
            e = os.path.splitext(g[0])[1].lower()
            ext = e if e in (".png", ".webp") else ".jpg"
        if name == "scan_text" and o["txt"]:
            ext = ".txt"
        film = name == "watermark" and fm.kind_of(g[0]) == "video"
        if name == "watermark":
            e = os.path.splitext(g[0])[1].lower()
            ext = ".mp4" if film else e if e in (".png", ".webp") else ".jpg"
        out = media.unique_path(t.opts["folder"], stem, suf, ext)
        try:
            if name == "scan_text":
                ocr.read(g[0], out, o["lang"], os.path.join(MODEL_DIR, "ocr"), prog, stop)
            elif film:
                import tempfile
                ff = self._ready(t, "Reading the file")
                tmp = tempfile.mkdtemp(prefix="grabhawk_wm_")
                try:
                    mark.video(ff, g[0], media.half(out), o, media.probe(g[0]), tmp, self._prog(t, "Putting on the watermark"), stop)
                    os.replace(media.half(out), out)
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)
            elif name == "watermark":
                mark.picture(g[0], out, o)
            elif name == "join_pdf":
                tools.join_pdf(g, out, prog, stop)
            elif name == "pages_pdf":
                tools.join_pdf(g, out, prog, stop, tools.parse_pages(o["pages"], fm.pdf_pages(g[0])))
            elif name == "small_pdf":
                tools.small_pdf(g[0], out, o["level"], prog, stop)
            elif name == "pics_pdf":
                tools.pics_pdf(g, out, prog, stop)
            elif name == "small_pics":
                tools.small_pic(g[0], out, o["level"])
            elif name == "zip":
                tools.make_zip(g, out, prog, stop)
            elif name == "join_videos":
                ff = self._ready(t, "Reading the files")
                infos = [media.probe(f) for f in g]
                if not all(i.get("has_video") for i in infos):
                    raise ValueError("One of these files has no video in it.")
                media.run_ffmpeg(tools.join_cmd(ff, g, infos, media.half(out)), sum(i.get("duration") or 0 for i in infos), self._prog(t, "Joining"), stop)
                os.replace(media.half(out), out)
            else:
                tools.website(o["url"], out, o["long"])
        except BaseException:
            for f in (out, media.half(out)):
                if os.path.exists(f):
                    os.remove(f)
            raise
        self._finish_local(t, out)

    def _start_made(self, made):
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
        tmp = media.half(out)
        try:
            media.run_ffmpeg(media.build_convert(ff, t.src, tmp, c, info), media.convert_length(c, info), self._prog(t, f"Converting to {c['fmt']}"), lambda: t.cancel)
            if not os.path.exists(tmp):
                raise ValueError("This file is damaged or not complete: almost nothing in it can be read. Download or copy it again.")
            os.replace(tmp, out)
        except BaseException:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise
        self._finish_local(t, out, media.convert_length(c, info) if c["fmt"] in media.VIDEO_FMTS + ("GIF",) else 0)

    def run_convert_img(self, t):
        c = t.opts["conv"]
        if not fm.pillow_ok():
            raise ValueError("The picture converter is missing. Download GrabHawk again.")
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
            made = fm.pdf_to_images(t.src, base, c["fmt"], prog, lambda: t.cancel, max_side=int(c.get("max_side") or 0), dpi=c.get("dpi") or 150, pages=c.get("pages") or "")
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
        tmp = tempfile.mkdtemp(prefix="grabhawk_arc_", dir=o["folder"])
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
