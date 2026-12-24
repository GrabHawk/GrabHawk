"""Downloading from links: what yt-dlp is asked for, progress, and the finished files. Part of GrabHawk's job queue."""
from core.app import *  # noqa: F401,F403 - the shared settings, helpers and tools of GrabHawk
from core.queue import Task
from download import playlist as og_playlist


class DownloadJobs:
    def add(self, urls, opts, start):
        if not isinstance(urls, list) or not urls:
            raise ValueError("No valid links found.")
        if len(urls) > MAX_URLS:
            raise ValueError(f"Please add at most {MAX_URLS} links at a time.")
        clean = []
        for u in urls:
            try:
                clean.append(sec.tidy_url(sec.clean_url(u)))
            except sec.ValidationError:
                continue
        urls = list(dict.fromkeys(clean))
        if not urls:
            raise ValueError("No valid links found. Local network addresses and non-web links are blocked.")
        if len(self.tasks) + len(urls) > MAX_TASKS:
            raise ValueError("The queue is full. Clear the finished items first.")
        opts = clean_opts(opts, self.settings["folder"])
        for k in CLIP_ONLY:
            opts[k] = DEFAULT_OPTS[k]
        self.settings["opts"] = {k: v for k, v in opts.items() if k in DEFAULT_OPTS and k not in CLIP_ONLY}
        self.settings["folder"] = opts["folder"]
        recent = [f for f in self.settings.get("recent_folders", []) if f != opts["folder"]]
        self.settings["recent_folders"] = ([opts["folder"]] + recent)[:6]
        save_json(SETTINGS_FILE, self.settings)
        live = {(t.url, t.opts["kind"], t.opts["fmt"]) for t in self.tasks
                if t.status in BUSY + ("Queued", "Waiting")}
        before = {h.get("url") for h in self.history}
        added = skipped = 0
        with self.lock:
            for u in urls:
                if (u, opts["kind"], opts["fmt"]) in live:
                    skipped += 1
                    continue
                t = Task(u, dict(opts))
                if not start:
                    t.status = "Waiting"
                self.tasks.append(t)
                added += 1
        return {"added": added, "skipped": skipped, "again": sum(1 for u in urls if u in before)}

    # ---- yt-dlp plumbing
    def base_opts(self):
        s = self.settings
        o = {"quiet": True, "no_warnings": True, "noprogress": True, "logger": QuietLogger(),
             "retries": 8, "fragment_retries": 8, "socket_timeout": 25}
        if s.get("cookies", "None") != "None":
            o["cookiesfrombrowser"] = (s["cookies"].lower(),)
        if s.get("proxy"):
            o["proxy"] = s["proxy"]
        rt = {"deno": {}}
        deno = find_js_runtime("deno")
        if deno and deno != "deno":
            rt["deno"] = {"path": deno}
        if s.get("allow_node"):  # off by default: only Deno runs YouTube's code in a sandbox
            for name in ("node", "bun", "quickjs"):
                path = find_js_runtime(name)
                if path:
                    rt[name] = {"path": path}
        o["js_runtimes"] = rt
        if s.get("remote_solver"):
            o["remote_components"] = ["ejs:github"]
        return o

    def playlist(self, url):
        """The videos of a playlist, channel or profile, to choose from."""
        r = og_playlist.read(sec.clean_url(url), self.base_opts())
        if not r["items"]:
            raise ValueError("No list of videos was found at this link.")
        return r

    def info(self, url, playlist):
        url = sec.clean_url(url)
        o = self.base_opts()
        o.update({"skip_download": True, "noplaylist": not playlist})
        if playlist:
            o["extract_flat"] = "in_playlist"
        with yt_dlp.YoutubeDL(o) as ydl:
            info = ydl.extract_info(url, download=False)
        is_pl = info.get("_type") in ("playlist", "multi_video")
        thumb = info.get("thumbnail") or ""
        if not thumb and info.get("thumbnails"):
            thumb = info["thumbnails"][-1].get("url", "")
        if not thumb and is_pl:
            for e in (info.get("entries") or []):
                if e and (e.get("thumbnail") or e.get("thumbnails")):
                    thumb = e.get("thumbnail") or e["thumbnails"][-1].get("url", "")
                    break
        formats = []
        if not is_pl:
            best, audio_sz = {}, 0
            for f in info.get("formats") or []:
                sz = f.get("filesize") or f.get("filesize_approx") or 0
                has_v = f.get("vcodec") not in (None, "none")
                has_a = f.get("acodec") not in (None, "none")
                if has_v and (f.get("height") or f.get("width")):
                    res = min(x for x in (f.get("width"), f.get("height")) if x)
                    cur = best.get(res, (0, True))
                    if sz >= cur[0]:
                        best[res] = (sz, has_a)
                elif has_a:
                    audio_sz = max(audio_sz, sz)
            for res, (sz, muxed) in sorted(best.items(), reverse=True)[:9]:
                formats.append({"h": res, "size": (sz if muxed or not sz else sz + audio_sz)})
        chapters, heat = [], []
        cap = None
        if not is_pl and not info.get("duration") and not info.get("is_live") and info.get("url"):
            try:  # plain video links: ask FFmpeg for the length
                info["duration"] = media.probe_url_duration(sec.clean_url(info["url"]))
            except sec.ValidationError:
                pass
        if not is_pl:
            try:
                cap = ht.pick_caption(info)
            except Exception:
                cap = None  # captions are optional; they must never break reading a link
            self._info_cache[url] = {
                "title": str(info.get("title") or ""), "uploader": str(info.get("uploader") or ""),
                "tags": [str(x) for x in (info.get("tags") or [])][:40],
                "categories": [str(x) for x in (info.get("categories") or [])][:3],
                "language": str(info.get("language") or "en"), "duration": float(info.get("duration") or 0),
                "cap": cap, "segs": None, "heat": []}
            while len(self._info_cache) > 20:
                self._info_cache.pop(next(iter(self._info_cache)))
            chapters = [{"start": float(c.get("start_time") or 0), "end": float(c.get("end_time") or 0),
                         "title": c.get("title") or ""} for c in (info.get("chapters") or [])]
            heat = [[round(float(h["start_time"]), 1), round(float(h["end_time"]), 1), round(float(h.get("value") or 0), 3)]
                    for h in (info.get("heatmap") or []) if "start_time" in h and "end_time" in h]
            self._info_cache[url]["heat"] = heat
        return {
            "formats": formats, "chapters": chapters, "heatmap": heat, "title": info.get("title") or "Unknown", "uploader": info.get("uploader") or info.get("channel") or "",
            "duration": info.get("duration") or 0, "thumb": thumb, "platform": platform_of(url),
            "is_playlist": is_pl, "count": len(list(info.get("entries") or [])) if is_pl else 1,
            "subs": list((info.get("subtitles") or {}).keys())[:12],
            "auto": len(info.get("automatic_captions") or {}), "height": info.get("height") or 0,
            "views": info.get("view_count") or 0, "captions": cap is not None,
        }

    def ydl_opts(self, t, is_playlist, level=0):
        o, s = t.opts, self.settings
        op = self.base_opts()
        base = TEMPLATES.get(s.get("template", "Title"), TEMPLATES["Title"])
        tmpl = (f"%(playlist_title|Playlist).100B/%(playlist_index|0)s - {base}.%(ext)s"
                if is_playlist else f"{base}.%(ext)s")
        if o.get("clip_tag"):
            tmpl = "%(title).70B (clips)/" + str(o["clip_tag"]).replace("%", "%%") + " %(title).60B.%(ext)s"
        op.update({"paths": {"home": o["folder"]}, "outtmpl": tmpl,
                   "noplaylist": not o["playlist"], "overwrites": False,
                   "progress_hooks": [self.hook(t)], "postprocessor_hooks": [self.pp_hook(t)],
                   "concurrent_fragment_downloads": int(s.get("fragments", 4))})
        try:
            if int(o.get("max_items") or 0) > 0 and o["playlist"]:
                op["playlistend"] = int(o["max_items"])
        except Exception as ex:
            log(f"ydl_opts: {type(ex).__name__}: {ex}")
        if float(s.get("limit_mb") or 0) > 0:
            op["ratelimit"] = int(float(s["limit_mb"]) * 1048576)
        if os.path.isfile(os.path.join(BASE_DIR, "ffmpeg.exe")):
            op["ffmpeg_location"] = BASE_DIR

        kind, fmt = o["kind"], o["fmt"]
        pps, post = [], []
        if kind == "Audio":
            op["format"] = "bestaudio/best"
            pp = {"key": "FFmpegExtractAudio", "preferredcodec": fmt.lower()}
            if fmt in ("MP3", "M4A", "OPUS"):
                pp["preferredquality"] = AUDIO_Q.get(o["quality"], "320")
            post.append(pp)
        elif kind == "Video":
            op["format"] = "bv*+ba/b"
            srt = sort_for(fmt, qheight(o["quality"]), o["compat"])
            if srt:
                op["format_sort"] = srt
            op["merge_output_format"] = fmt.lower()
        else:
            op["skip_download"] = True

        if kind in ("Video", "Audio"):
            cs, ce = parse_time(o.get("clip_start")), parse_time(o.get("clip_end"))
            if cs is not None or ce is not None:
                op["download_ranges"] = yt_dlp.utils.download_range_func(
                    [], [(cs or 0, ce if ce is not None else float("inf"))])
                op["force_keyframes_at_cuts"] = bool(o.get("precise", True))
        if kind == "Thumbnail" or (kind in ("Video", "Audio") and (o["thumb"] or o["embed_thumb"])):
            op["writethumbnail"] = True
            img = fmt.lower() if kind == "Thumbnail" else "jpg"
            pps.append({"key": "FFmpegThumbnailsConvertor", "format": img, "when": "before_dl"})
        if kind == "Subtitles" or (kind in ("Video", "Audio") and o["subs"]):
            op["writesubtitles"] = True
            op["writeautomaticsub"] = bool(o["auto_subs"]) or kind == "Subtitles"
            langs = [x.strip() for x in str(o["langs"]).split(",") if x.strip()] or ["en"]
            op["subtitleslangs"] = langs
            sf = fmt.lower() if kind == "Subtitles" else "srt"
            op["subtitlesformat"] = f"{sf}/best"
            pps.append({"key": "FFmpegSubtitlesConvertor", "format": sf, "when": "before_dl"})
            if kind == "Video" and o["embed_subs"]:
                post.append({"key": "FFmpegEmbedSubtitle", "already_have_subtitle": True})
        if kind in ("Video", "Audio"):
            if o["desc"]:
                op["writedescription"] = True
            if o["metadata"]:
                post.append({"key": "FFmpegMetadata", "add_metadata": True, "add_chapters": True})
            if o["embed_thumb"] and fmt not in ("WEBM", "WAV"):
                post.append({"key": "EmbedThumbnail", "already_have_thumbnail": bool(o["thumb"])})
        op["postprocessors"] = pps + post
        if level and kind == "Video":  # fallbacks when the preferred quality is not offered
            op.pop("format_sort", None)
            op["format"] = "bv*+ba/b" if level == 1 else "b/bv*+ba"
        return op

    def hook(self, t):
        last = [0.0]

        def h(d):
            if t.cancel:
                raise UserCancel()
            info = d.get("info_dict") or {}
            if d.get("filename"):
                t.saving.add(os.path.abspath(d["filename"]))
            if info.get("title") and t.title == t.url:
                t.title = info["title"]
            if d.get("status") == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                done = d.get("downloaded_bytes", 0)
                if total:
                    t.progress = min(done / total, 1.0)
                t.speed = d.get("speed") or 0
                t.eta = d.get("eta")
                t.status = "Downloading"
                idx, n = info.get("playlist_index"), info.get("n_entries")
                t.detail = f"Item {idx} of {n}" if idx and n else ""
                last[0] = time.time()
            elif d.get("status") == "finished":
                t.progress, t.speed, t.eta = 1.0, 0, None
                t.status, t.detail = "Processing", "Finalizing"
        return h

    def pp_hook(self, t):
        def h(d):
            if t.cancel:
                raise UserCancel()
            if d.get("status") == "started":
                t.status = "Processing"
                t.detail = "Processing: " + str(d.get("postprocessor", ""))
        return h

    @staticmethod
    def files_of(info, kind):
        out = []

        def walk(i):
            if not i:
                return
            if i.get("entries"):
                for e in i["entries"]:
                    walk(e)
                return
            if kind in ("Video", "Audio"):
                for rd in i.get("requested_downloads") or []:
                    fp = rd.get("filepath") or rd.get("_filename")
                    if fp:
                        out.append(fp)
            elif kind == "Thumbnail":
                out.extend(x["filepath"] for x in (i.get("thumbnails") or []) if x.get("filepath"))
            else:
                out.extend(x["filepath"] for x in (i.get("requested_subtitles") or {}).values()
                           if x.get("filepath"))
        walk(info)
        return out

    def run_task(self, t):
        o = t.opts
        t.status, t.detail = "Starting", "Connecting"
        try:
            os.makedirs(o["folder"], exist_ok=True)
            try:
                if shutil.disk_usage(o["folder"]).free < 200 * 1048576:
                    raise ValueError("Not enough free disk space in this folder.")
            except OSError:
                pass
            is_pl = False
            try:
                po = self.base_opts()
                po.update({"skip_download": True, "extract_flat": True, "noplaylist": not o["playlist"]})
                with yt_dlp.YoutubeDL(po) as y:
                    probe = y.extract_info(t.url, download=False)
                if probe:
                    pt = probe.get("title")
                    if pt:
                        t.title = f"{pt} · {o['clip_label']}" if o.get("clip_label") else pt
                    t.thumb = probe.get("thumbnail") or t.thumb
                    is_pl = bool(o["playlist"]) and probe.get("_type") in ("playlist", "multi_video")
            except UserCancel:
                raise
            except Exception as ex:
                log(f"run_task: {type(ex).__name__}: {ex}")
            if t.cancel:
                raise UserCancel()
            levels = (0, 1, 2) if o["kind"] == "Video" else (0,)
            for lvl in levels:
                try:
                    with yt_dlp.YoutubeDL(self.ydl_opts(t, is_pl, lvl)) as ydl:
                        info = ydl.extract_info(t.url, download=True)
                    break
                except UserCancel:
                    raise
                except Exception as err:
                    low = str(err).lower()
                    if lvl < levels[-1] and not t.cancel and "format" in low and "not available" in low:
                        t.detail = "Trying another quality"
                        continue
                    raise
            t.files = self.files_of(info, o["kind"])
            note = ""
            t.status, t.progress, t.speed, t.eta = "Done", 1.0, 0, None
            n = len(t.files)
            t.detail = (os.path.basename(t.files[0]) + (f"  (+{n - 1} more)" if n > 1 else "")) if n else "Saved to folder"
            if note:
                t.detail += " · " + note
            self.finish(t)
        except Exception as e:
            if t.cancel or isinstance(e, UserCancel):
                t.status, t.detail = "Cancelled", "Cancelled"
                if t not in self.tasks:       # taken off the list while it was running
                    self.tidy(t)
            else:
                t.status = "Error"
                t.detail, t.fix = friendly_error(e)
                for f in [x for x in t.saving if x.endswith(".unknown_video")]:      # a page or a text, saved as if it were a video
                    t.detail, t.fix = friendly_error("There is no video")
                    if os.path.isfile(f):
                        os.remove(f)
                t.raw = ANSI_RE.sub("", str(e)).strip()[:800]
                log(f"download from {urllib.parse.urlparse(t.url).hostname} failed: {type(e).__name__}: {t.raw[-500:]}")
            t.speed, t.eta = 0, None
