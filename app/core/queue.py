"""GrabHawk's job queue: one list of tasks (downloads, conversions, subtitles), run a few at a time, saved between starts."""
from core.app import *  # noqa: F401,F403 - the shared settings, helpers and tools of GrabHawk
import copy

from subtitles import speech as og_speech


class Task:
    _n = 0

    def __init__(self, url, opts):
        Task._n += 1
        self.id = Task._n
        self.url = url
        self.opts = opts
        self.title = url
        self.platform = platform_of(url)
        self.thumb = ""
        self.status = "Queued"
        self.progress = 0.0
        self.speed = 0
        self.eta = None
        self.detail = ""
        self.raw = ""
        self.fix = ""
        self.files = []
        self.warn = ""  # shown on the clip card when the result is not exactly what was asked
        self.cancel = False
        self.job, self.src, self.result = "download", "", None
        self.saving = set()  # the files a download is writing, to tidy up what is left of them
        self.req = None  # a job on a file: (which kind, what it was asked for), so it can go on after a restart

    def to_dict(self):
        o = self.opts
        return {"id": self.id, "url": self.url, "title": self.title, "platform": self.platform,
                "thumb": self.thumb, "status": self.status, "progress": round(self.progress, 4),
                "speed": self.speed, "eta": self.eta, "detail": self.detail, "fix": self.fix, "raw": self.raw, "job": self.job, "ready": self.result is not None,
                "kind": o["kind"], "fmt": o["fmt"], "quality": o["quality"],
                "folder": o["folder"], "file": self.files[0] if self.files else "", "post": post_info(o), "warn": self.warn}


class QueueBase:
    def __init__(self):
        os.makedirs(APP_DIR, exist_ok=True)
        self.settings = clean_settings(load_json(SETTINGS_FILE, {}))
        hist = load_json(HISTORY_FILE, []) if self.settings["save_history"] else []
        self.hist_n, self.hist_gone = 0, []
        self.history = [h for h in hist if isinstance(h, dict)][:300] if isinstance(hist, list) else []
        self.tasks = []
        self.lock = threading.RLock()
        self.model_job = {}
        self.hold = False       # Pause: what runs is finished, nothing new starts
        self.ffmpeg_ok = setup_ffmpeg()
        self._sig = None
        self._info_cache = {}
        queue = load_json(QUEUE_FILE, []) if self.settings["save_history"] else []
        for it in (queue if isinstance(queue, list) else [])[:MAX_TASKS]:
            try:
                if it.get("convert") or it.get("again"):
                    for t in self._again(it):
                        t.thumb, t.status, t.detail = str(it.get("thumb", ""))[:80], "Waiting", "Interrupted. Press Start to resume."
                        self.tasks.append(t)
                    continue
                url = sec.clean_url(it["url"])
                t = Task(url, clean_opts(it["opts"], self.settings["folder"], allow_clip=True))
                t.title, t.thumb = sec.clean_text(it.get("title") or url, 200), str(it.get("thumb", ""))[:2048]
                t.status, t.detail = "Waiting", "Interrupted. Press Start to resume."
                self.tasks.append(t)
            except Exception as ex:
                log(f"__init__: {type(ex).__name__}: {ex}")

    def _again(self, it):
        """A job on a file from the last time, checked and made anew from what it was asked for (never started here)."""
        if it.get("convert"):                      # written by the version before
            return self.add_convert([it["convert"]], it["opts"], queue=False)
        d = it["ask"]
        if it["again"] == "tool":
            return self.add_tool(d, queue=False)
        if it["again"] == "burn":
            return self.add_burn(d["path"], d["segments"], d["style"], d["opts"], d["folder"], d.get("edit"), queue=False)
        return self.add_convert([d["path"]], d, queue=False)

    def persist(self):
        if not self.settings.get("save_history", True):
            return
        sig = tuple((t.id, t.status in BUSY + ("Queued", "Waiting")) for t in self.tasks)
        if sig == self._sig:
            return
        self._sig = sig
        save_json(QUEUE_FILE, [{"again": t.req[0], "ask": {**t.req[1], "same_folder": False, "folder": t.opts["folder"]}, "thumb": t.thumb} if t.req is not None
                               else {"url": t.url, "opts": t.opts, "title": t.title, "thumb": t.thumb}
                               for t in self.tasks if (t.job == "download" or t.req is not None) and t.status in BUSY + ("Queued", "Waiting")])

    def start(self):
        threading.Thread(target=self._scheduler, daemon=True).start()

    def active_count(self):
        return sum(1 for t in self.tasks if t.status in BUSY)

    def _scheduler(self):
        while True:
            time.sleep(0.3)
            try:
                with self.lock:
                    limit = max(1, int(self.settings.get("parallel", 2)))
                    active = self.active_count()
                    local_busy = any(x.job != "download" and x.status in BUSY for x in self.tasks)
                    for t in self.tasks:
                        if active >= limit or self.hold:
                            break
                        if t.status == "Queued":
                            if t.job != "download":
                                if local_busy:
                                    continue
                                local_busy = True
                            t.status = "Starting"
                            active += 1
                            threading.Thread(target=self.run_task if t.job == "download" else self.run_local, args=(t,), daemon=True).start()
                    self.persist()
            except Exception as ex:
                log(f"_scheduler: {type(ex).__name__}: {ex}")

    # ---- API actions
    def hist_sig(self):
        """Changes whenever the history changes, so the page only gets the whole list when there is something new in it."""
        h = self.history
        return f"{len(h)}|{h[0].get('time', '')}|{h[0].get('file', '')}|{self.hist_n}" if h else f"0|{self.hist_n}"

    def forget(self, time, file):
        """Take one line out of the history. The file itself is never touched."""
        with self.lock:
            hit = [(i, h) for i, h in enumerate(self.history) if h.get("time") == time and h.get("file") == file]
            self.history = [h for h in self.history if not (h.get("time") == time and h.get("file") == file)]
            self.hist_n += 1
            self.hist_gone = hit
            save_json(HISTORY_FILE, self.history)
            return len(hit)

    def forget_gone(self):
        """Takes every line whose file is not there any more off the list. One undo brings them all back."""
        away = set(self.gone())
        with self.lock:
            hit = [(i, h) for i, h in enumerate(self.history) if h.get("file") in away]
            if hit:
                self.history = [h for h in self.history if h.get("file") not in away]
                self.hist_n += 1
                self.hist_gone = hit
                save_json(HISTORY_FILE, self.history)
            return len(hit)

    def unforget(self):
        """Undo the last forget: the line goes back to its place."""
        with self.lock:
            hit, self.hist_gone = self.hist_gone, []
            for i, h in hit:
                self.history.insert(min(i, len(self.history)), h)
            self.hist_n += 1
            save_json(HISTORY_FILE, self.history)
            return len(hit)

    def gone(self):
        """Which files of the history are no longer where they were saved."""
        with self.lock:
            files = [h.get("file") for h in self.history[:200]]
        return [f for f in dict.fromkeys(files) if f and not os.path.exists(f)]

    def state(self, have=""):
        self.ffmpeg_ok = shutil.which("ffmpeg") is not None
        with self.lock:
            sig = self.hist_sig()
            return {"tasks": [t.to_dict() for t in self.tasks], "history": None if have == sig else self.history[:200], "hsig": sig,
                    "hold": self.hold, "settings": public_settings(self.settings), "ffmpeg": self.ffmpeg_ok, "ytdlp": YTDLP_VERSION,
                    "frozen": FROZEN, "win": WIN, "templates": list(TEMPLATES), "version": APP_VERSION,
                    "places": places(), "langs": langpk.listing(LANG_DIRS, self.settings.get("lang") or ""),
                    "platforms": [p[0] for p in PLATFORMS]}

    # ---- local media jobs: converter and Subtitle Studio
    def _local(self, src, o, job, title):
        t = Task(src, o)
        t.job, t.src, t.platform, t.title = job, src, "Local file", title
        return t

    def _need_room(self, n):
        if len(self.tasks) + n > MAX_TASKS:
            raise ValueError("The queue is full. Clear the finished items first.")

    def task_result(self, tid):
        t = self.find(tid)
        if not t or t.result is None:
            raise ValueError("The result is not ready yet.")
        return t.result

    def _prog(self, t, label, base=0.0, span=1.0):
        t0 = time.time()

        def cb(frac, _speed=""):
            t.status, t.progress = "Downloading", base + span * frac
            t.detail = label
            t.eta = int((time.time() - t0) * (1 - frac) / max(frac, 0.02)) if frac > 0.03 else None
        return cb

    def run_local(self, t):
        try:
            with media.job_names():
                getattr(self, "run_" + t.job)(t)
        except Exception as e:
            if t.cancel or isinstance(e, media.Cancelled):
                t.status, t.detail = "Cancelled", "Cancelled"
            else:
                t.status = "Error"
                t.detail, t.fix = friendly_error(e)
                t.raw = ANSI_RE.sub("", str(e)).strip()[:800]
                log(f"{t.job} {t.opts.get('fmt', '')} failed: {type(e).__name__}: {t.raw[-500:]}")
            t.speed, t.eta = 0, None

    def _ready(self, t, what):
        ff = media.tool("ffmpeg")
        if not ff:
            raise RuntimeError("FFmpeg is missing")
        t.status, t.detail = "Starting", what
        return ff

    def _finish_local(self, t, out, expect=0):
        """expect: how many seconds the new file should have. A damaged source gives a much shorter one without any error."""
        short = ""
        if expect > 3:
            got = media.probe(out).get("duration") or 0
            if got < expect * 0.1:
                os.remove(out)
                raise ValueError("This file is damaged or not complete: almost nothing in it can be read. Download or copy it again.")
            if got < expect * 0.9 - 1:
                short = f"Only {int(got) // 60}:{int(got) % 60:02d} of {int(expect) // 60}:{int(expect) % 60:02d} could be read. The original file is damaged or not complete."
        t.files, t.status, t.progress, t.speed, t.eta = [out], "Done", 1.0, 0, None
        t.detail = short or os.path.basename(out)
        self.finish(t)

    # ---- local thumbnails: "og:<id>" values, served by /api/lthumb?id=<id> from THUMB_DIR only
    def local_thumb(self, path):
        try:
            if not path or os.path.splitext(path)[1].lower() not in media.VIDEO_EXT or not os.path.isfile(path):
                return ""
            st = os.stat(path)
            tid = hashlib.sha256(f"{os.path.abspath(path)}|{st.st_size}|{int(st.st_mtime)}".encode("utf-8", "replace")).hexdigest()[:24]
            dst = os.path.join(THUMB_DIR, tid + ".jpg")
            if os.path.isfile(dst):
                return "og:" + tid
            os.makedirs(THUMB_DIR, exist_ok=True)
            files = sorted((os.path.join(THUMB_DIR, f) for f in os.listdir(THUMB_DIR)), key=os.path.getmtime)
            for f in files[:-800]:  # keep the cache small
                try:
                    os.remove(f)
                except OSError:
                    pass
            dur = 0
            try:
                dur = media.probe(path).get("duration") or 0
            except Exception as ex:
                log(f"local_thumb: {type(ex).__name__}: {ex}")
            return "og:" + tid if media.frame_jpg(path, dst, dur) else ""
        except Exception:
            return ""

    def find(self, tid):
        return next((t for t in self.tasks if t.id == tid), None)

    def cancel(self, tid):
        t = self.find(tid)
        if t and t.status in BUSY + ("Queued", "Waiting"):
            t.cancel = True
            if t.status in ("Queued", "Waiting"):
                t.status, t.detail = "Cancelled", "Cancelled"

    def remove(self, tid):
        t = self.find(tid)
        if t:
            if t.status in BUSY:
                t.cancel = True
            with self.lock:
                self.tasks.remove(t)
            if t.status in ("Cancelled", "Error"):
                self.tidy(t)

    def tidy(self, t):
        """What a stopped download left behind (.part, .ytdl). Only names this very download was writing, never a finished file."""
        busy = {f for x in self.tasks if x is not t and x.status not in ("Done", "Cancelled", "Error") for f in x.saving}
        for f in t.saving - busy:
            d, n = os.path.split(f)
            try:
                left = [x for x in os.listdir(d) if x.startswith(n + ".") and re.fullmatch(r"(part|ytdl|part-Frag\d+(\.part)?|temp)", x[len(n) + 1:])]
            except OSError:
                continue
            for x in left:
                try:
                    os.remove(os.path.join(d, x))
                except OSError:
                    pass
        t.saving = set()

    def retry(self, tid, folder=""):
        """Tries a failed job again. With a folder: it, and the other jobs that failed on the same folder, are saved there instead."""
        t = self.find(tid)
        if t and folder and t.status == "Error":
            new, old = sec.clean_folder(folder, EXTRA_FORBIDDEN), t.opts.get("folder")
            for x in list(self.tasks):
                if x is not t and x.status == "Error" and x.fix == "folder" and x.opts.get("folder") == old:
                    x.opts["folder"] = new
                    self.retry(x.id)
            t.opts["folder"] = new
        if t and t.status in ("Error", "Cancelled"):
            t.status, t.cancel, t.progress, t.detail, t.fix = "Queued", False, 0.0, "", ""

    def first(self, tid):
        """This one is next: it goes in front of everything else that waits."""
        with self.lock:
            t = self.find(tid)
            if not t or t.status not in ("Queued", "Waiting"):
                raise ValueError("Only a job that is still waiting can go first.")
            self.tasks.remove(t)
            at = next((i for i, x in enumerate(self.tasks) if x.status in ("Queued", "Waiting")), len(self.tasks))
            self.tasks.insert(at, t)
            t.status = "Queued"
            self._sig = None

    def start_all(self):
        self.hold = False
        for t in self.tasks:
            if t.status == "Waiting":
                t.status = "Queued"

    def cancel_all(self):
        for t in list(self.tasks):
            self.cancel(t.id)

    def clear_finished(self):
        with self.lock:
            gone = [t for t in self.tasks if t.status in ("Error", "Cancelled")]
            self.tasks = [t for t in self.tasks if t.status not in ("Done", "Error", "Cancelled")]
        for t in gone:
            self.tidy(t)

    def save_settings(self, data):
        if not isinstance(data, dict):
            raise ValueError("Invalid settings.")
        new = {}
        if "folder" in data:
            new["folder"] = sec.clean_folder(data["folder"], EXTRA_FORBIDDEN)
        for key, allowed in (("template", TEMPLATES), ("cookies", BROWSERS), ("theme", ("dark", "light", "system")),
                             ("accent", ("ember", "cobalt", "emerald", "rose")),
                             ("ui_mode", ("easy", "pro")), ("lang", tuple(langpk.BUILTIN) + tuple(langpk.packs(LANG_DIRS)))):
            if key in data and data[key] in allowed:
                new[key] = data[key]
        if "fx" in data:
            new["fx"] = "reduced" if data["fx"] in ("reduced", "low", "off") else "full"
        if "proxy" in data:
            px = str(data["proxy"]).strip()
            if px and not PROXY_RE.match(px):
                raise ValueError("The proxy address is not valid. Use something like http://127.0.0.1:8080")
            new["proxy"] = px
        for k in ("auto_open", "sound", "awake", "auto_update", "app_updates", "onboarded", "ask_location", "save_history", "allow_node", "remote_solver", "speak", "rail_min", "clip_watch", "tours_off"):
            if k in data:
                new[k] = bool(data[k])
        if "win" in data:
            new["win"] = clean_win(data["win"])
        if "tours" in data:
            new["tours"] = clean_tours(data["tours"])
        if "conv_last" in data:
            new["conv_last"] = clean_conv(data["conv_last"])
        if "cap_looks" in data:
            new["cap_looks"] = clean_looks(data["cap_looks"])
        for k, lo, hi in (("parallel", 1, 4), ("fragments", 1, 8)):
            if k in data:
                try:
                    new[k] = max(lo, min(hi, int(data[k])))
                except (TypeError, ValueError):
                    pass
        if "limit_mb" in data:
            try:
                new["limit_mb"] = max(0.0, min(1000.0, float(data["limit_mb"])))
            except (TypeError, ValueError):
                new["limit_mb"] = 0
        if isinstance(data.get("brand"), dict):
            b = dict(self.settings.get("brand") or {})
            b.update({k: v for k, v in data["brand"].items() if k in ("logo_pos", "logo_size", "style")})
            if data["brand"].get("logo") == "":
                b["logo"] = ""
            new["brand"] = clean_brand(b)
        self.settings.update(new)
        if not self.settings.get("save_history", True):
            self.wipe()
        save_json(SETTINGS_FILE, self.settings)

    def wipe(self):
        """Delete history, the saved queue and recent folders. Downloaded files are never touched."""
        with self.lock:
            self.history = []
            self.hist_n += 1
            self.settings["recent_folders"] = []
        shutil.rmtree(os.path.join(APP_DIR, "previews"), ignore_errors=True)
        shutil.rmtree(os.path.join(APP_DIR, "subtitle-drafts"), ignore_errors=True)
        for f in (HISTORY_FILE, QUEUE_FILE, os.path.join(APP_DIR, "subtitle-draft.json")):
            try:
                os.remove(f)
            except OSError:
                pass
        self._sig = None
        save_json(SETTINGS_FILE, self.settings)

    def space(self):
        """What GrabHawk keeps on this computer, and how much room each part takes."""
        def size(path):
            n = 0
            for d, _dirs, files in os.walk(path):
                for f in files:
                    try:
                        n += os.path.getsize(os.path.join(d, f))
                    except OSError:
                        pass
            return n
        out = []
        for k in og_speech.SPEC:
            if os.path.isdir(og_speech.folder(MODEL_DIR, k)):
                out.append({"id": "speech-" + k, "kind": "speech", "key": k, "size": size(og_speech.folder(MODEL_DIR, k)), "can": True})
        clips = os.path.join(APP_DIR, "clipping", "users")
        out.append({"id": "clips", "kind": "clips", "size": size(clips), "can": False})
        out.append({"id": "small", "kind": "small", "size": sum(size(os.path.join(APP_DIR, d)) for d in ("thumbs", "previews")), "can": True})
        return out

    def space_free(self, what):
        """Remove a speech model (it is downloaded again when it is needed) or the small preview pictures. Never a video or a clip."""
        if any(t.status in BUSY for t in self.tasks):
            raise ValueError("Something is still running. Try again when it is finished.")
        if what == "small":
            for d in ("thumbs", "previews"):
                shutil.rmtree(os.path.join(APP_DIR, d), ignore_errors=True)
        elif what.startswith("speech-") and what[7:] in og_speech.SPEC:
            with og_speech._rec_lock:
                og_speech._recs.clear()
            shutil.rmtree(og_speech.folder(MODEL_DIR, what[7:]), ignore_errors=True)
            if os.path.isdir(og_speech.folder(MODEL_DIR, what[7:])):
                raise ValueError("The speech model is in use. Close GrabHawk, open it again and try once more.")
        else:
            raise ValueError("That cannot be removed here.")
        return self.space()

    def reset(self):
        """Every setting as it was on the first day. The language, the history and the files stay."""
        keep = {k: self.settings.get(k) for k in ("lang", "onboarded", "tours", "tours_off", "recent_folders", "win", "brand", "cap_looks", "last_update_check")}
        with self.lock:
            self.settings.clear()
            self.settings.update(copy.deepcopy(DEFAULT_SETTINGS))
            self.settings.update({k: v for k, v in keep.items() if v is not None})
        save_json(SETTINGS_FILE, self.settings)

    def open_roots(self):
        cands = [self.settings["folder"]] + list(self.settings.get("recent_folders", [])) + [p["path"] for p in places()]
        for h in self.history:
            cands += [h.get("folder"), h.get("file")]
        for t in self.tasks:
            cands += [t.opts.get("folder")] + list(t.files)
        return [sec.norm_root(c) for c in cands if c]

    def open_safe(self, path):
        return bool(path) and sec.open_allowed(path, self.open_roots()) and open_path(path)

    def diagnose(self):
        """A plain-language health check for the things that most often make links fail."""
        import importlib.util as iu
        s, checks = self.settings, []

        def add(cid, label, ok, detail, fix="", needed=True):
            checks.append({"id": cid, "label": label, "ok": bool(ok), "detail": detail, "fix": fix, "needed": needed})
        add("ytdlp", "Download engine (yt-dlp)", True, f"Version {YTDLP_VERSION}")
        ejs = iu.find_spec("yt_dlp_ejs") is not None
        if ejs:
            add("ejs", "YouTube helper scripts", True, "Installed")
        elif s.get("remote_solver"):
            add("ejs", "YouTube helper scripts", True, "Will be fetched from GitHub when needed")
        else:
            add("ejs", "YouTube helper scripts", False, "Missing. Many YouTube links will fail.", "remote_solver" if FROZEN else "repair")
        deno = find_js_runtime("deno")
        others = [n for n in ("node", "bun", "quickjs") if find_js_runtime(n)]
        if deno:
            add("js", "YouTube helper app (Deno)", True, "Found. It runs YouTube's code in a sandbox.")
        elif others and s.get("allow_node"):
            add("js", "YouTube helper app", True, f"Using {others[0]} (not sandboxed)")
        elif others:
            add("js", "YouTube helper app", False, "Missing. Many YouTube links will fail. Press Install.", "install_deno")
        else:
            add("js", "YouTube helper app (Deno)", False, "Missing. Many YouTube links will fail. Press Install.", "install_deno")
        add("ffmpeg", "FFmpeg", shutil.which("ffmpeg") is not None, "Found" if shutil.which("ffmpeg") else "Not installed. HD video, MP3 and clips need it.", "ffmpeg")
        add("libass", "Caption renderer (for animated captions)", libass_ok(), "Found" if libass_ok() else "Your FFmpeg build cannot draw captions. Reinstall FFmpeg.", "ffmpeg", needed=False)
        st = media.engine_status(MODEL_DIR)
        add("speech", "Speech engine (automatic subtitles)", st["installed"], "Installed" if st["installed"] else "Optional. Only needed for automatic subtitles.",
            "" if (st["installed"] or FROZEN) else "speech", needed=False)
        if st["installed"]:
            ok = st["models"].get("base")
            busy = self.model_job.get("state") == "busy"
            size = "about 210 MB" if st.get("engine") == "sherpa" else "about 145 MB"
            add("model", "Speech model (for clip captions)", bool(ok), "Downloaded" if ok else (self.model_job.get("detail") or "Downloading…") if busy else
                (f"Not downloaded yet ({size}, one time). " + (self.model_job.get("msg") or "")).strip(), "" if ok or busy else "model", needed=False)
            if st.get("engine") == "sherpa":
                en = st["models"].get("en")
                add("model_en", "English speech model (exact word timing)", bool(en), "Downloaded" if en else
                    "Optional. Downloaded by itself the first time an English video is found (about 480 MB).", "", needed=False)
        try:
            socket.create_connection(("www.youtube.com", 443), timeout=4).close()
            add("internet", "Internet connection", True, "Can reach YouTube")
        except OSError:
            add("internet", "Internet connection", False, "Could not reach YouTube. Check your connection, VPN or firewall.")
        add("impersonate", "Extra site support (TikTok and others)", iu.find_spec("curl_cffi") is not None,
            "Installed" if iu.find_spec("curl_cffi") else "Optional. Helps with TikTok and some protected sites.",
            "" if (iu.find_spec("curl_cffi") or FROZEN) else "repair", needed=False)
        add("cookies", "Browser cookies", True, "Not used (only needed for login-only content)" if s.get("cookies", "None") == "None" else f"Using {s['cookies']}", needed=False)
        try:
            free = shutil.disk_usage(s["folder"] if os.path.isdir(s["folder"]) else os.path.expanduser("~")).free
            add("disk", "Free disk space", free > 1_000_000_000, f"{free / 1e9:.1f} GB free", needed=False)
        except OSError:
            pass
        return {"checks": checks, "ok": all(c["ok"] for c in checks if c["needed"])}

    def finish(self, t):
        o = t.opts
        if t.files and (not t.thumb or o.get("clip_start")):  # a finished clip shows its own frame
            t.thumb = next((x for x in (self.local_thumb(f) for f in t.files[:3]) if x), "") or t.thumb
        size = 0
        for fp in t.files:
            try:
                if os.path.isdir(fp):   # pages of a PDF, or an unpacked archive
                    size += sum(os.path.getsize(os.path.join(r, n)) for r, _d, fs in os.walk(fp) for n in fs)
                else:
                    size += os.path.getsize(fp)
            except OSError:
                pass
        if not self.settings.get("save_history", True):
            if self.settings.get("auto_open") and not any(x.status in BUSY + ("Queued",) for x in self.tasks):
                open_path(o["folder"])
            return
        with self.lock:
            self.history.insert(0, {
                "time": datetime.now().strftime("%Y-%m-%d %H:%M"), "title": t.title,
                "platform": t.platform, "kind": o["kind"], "fmt": o["fmt"], "quality": o["quality"],
                "folder": o["folder"], "file": t.files[0] if t.files else "", "count": len(t.files),
                "thumb": t.thumb, "url": t.url, "size": size, "post": post_info(o)})
            self.history = self.history[:300]
            save_json(HISTORY_FILE, self.history)
        if self.settings.get("auto_open") and not any(x.status in BUSY + ("Queued",) for x in self.tasks):
            open_path(o["folder"])
