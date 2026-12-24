"""Subtitle Studio: speech to text, editing, saving caption files and burning captions in. Part of GrabHawk's job queue."""
from core.app import *  # noqa: F401,F403 - the shared settings, helpers and tools of GrabHawk


class SubtitleJobs:
    @staticmethod
    def clean_sub_opts(o):
        o = o if isinstance(o, dict) else {}
        try:
            words = max(1, min(8, int(o.get("words", 5))))
        except (TypeError, ValueError):
            words = 5
        return {"language": o.get("language") if o.get("language") in media.LANGS else "auto", "task": "translate" if o.get("task") == "translate" else "transcribe",
                "model": o.get("model") if o.get("model") in media.MODELS else "base", "prompt": sec.clean_text(o.get("prompt"), 200), "words": words}

    def add_transcribe(self, path, opts):
        src = media.clean_media_path(path, media.MEDIA_EXT, EXTRA_FORBIDDEN)
        self._need_room(1)
        s = self.clean_sub_opts(opts)
        t = self._local(src, {"kind": "Subtitles", "fmt": "AI", "quality": s["model"], "folder": os.path.dirname(src), "sub": s}, "transcribe", os.path.basename(src))
        with self.lock:
            self.tasks.append(t)
        return {"id": t.id}

    @staticmethod
    def sub_rechunk(segs, n):
        segs = media.normalize_segments(segs)
        try:
            n = max(1, min(8, int(n)))
        except (TypeError, ValueError):
            n = 5
        return {"segments": media.make_chunks([w for s in segs for w in s["words"]], max_words=n)}

    def sub_import(self, path):
        p = media.clean_media_path(path, media.SUB_EXT, EXTRA_FORBIDDEN, max_bytes=5_000_000)
        with open(p, "r", encoding="utf-8-sig", errors="replace") as f:
            segs = media.parse_subs(f.read())
        if not segs:
            raise ValueError("No captions were found in that file.")
        return {"segments": segs}

    def _out_folder(self, src, folder):
        if folder:
            return sec.clean_folder(folder, EXTRA_FORBIDDEN)
        try:
            return sec.clean_folder(os.path.dirname(src), EXTRA_FORBIDDEN) if src else self.settings["folder"]
        except sec.ValidationError:
            return self.settings["folder"]

    def sub_export(self, path, segs, formats, style, folder, edit=None):
        segs = media.normalize_segments(segs)
        if not segs:
            raise ValueError("There are no captions to save.")
        src = media.clean_media_path(path, media.MEDIA_EXT, EXTRA_FORBIDDEN) if path else ""
        fol = self._out_folder(src, folder)
        os.makedirs(fol, exist_ok=True)
        info = media.probe(src) if src else {}
        ed = media.clean_edit(edit, info.get("duration") or 0)
        segs = media.shift_for_edit(segs, ed)
        if not segs:
            raise ValueError("There are no captions to save.")
        W, H = media.edit_size({"width": info.get("width") or 1920, "height": info.get("height") or 1080}, ed)
        stem, files = (media.safe_stem(src) if src else "subtitles"), []
        for f in [x for x in dict.fromkeys(formats if isinstance(formats, list) else ["SRT"]) if x in ("SRT", "VTT", "ASS", "TXT")] or ["SRT"]:
            body = {"SRT": media.to_srt, "VTT": media.to_vtt, "TXT": media.to_txt}.get(f)
            text = body(segs) if body else media.build_ass(segs, style, W, H)
            out = media.unique_path(fol, stem, "", "." + f.lower())
            with open(out, "w", encoding="utf-8") as fh:
                fh.write(text)
            files.append(out)
        return {"files": files}

    def sub_preview(self, path, seg, style, t):
        src = media.clean_media_path(path, media.MEDIA_EXT, EXTRA_FORBIDDEN)
        segs = media.normalize_segments([seg])
        if not segs:
            raise ValueError("Select a caption first.")
        ff = media.tool("ffmpeg")
        if not ff:
            raise RuntimeError("FFmpeg is missing")
        try:
            tt = float(t)
        except (TypeError, ValueError):
            tt = segs[0]["start"]
        info = media.probe(src)
        return {"image": media.preview_png(ff, src, info, segs[0], style, max(0.0, min(tt, (info.get("duration") or tt)))) }

    def add_burn(self, path, segs, style, opts, folder, edit=None, queue=True):
        src = media.clean_media_path(path, media.VIDEO_EXT, EXTRA_FORBIDDEN)
        segs = media.normalize_segments(segs)
        ed = media.clean_edit(edit)
        if not segs and not (ed["cuts"] or ed["texts"] or ed["ratio"] != "original" or ed["speed"] != 1 or ed["volume"] != 1 or ed["fade"]):
            raise ValueError("There are no captions to add.")
        self._need_room(1)
        o = opts if isinstance(opts, dict) else {}
        b = {"fmt": o.get("fmt") if o.get("fmt") in ("MP4", "MKV", "MOV") else "MP4", "quality": o.get("quality") if o.get("quality") in media.CRF else "Balanced",
             "speed": o.get("speed") if o.get("speed") in media.PRESET else "Balanced"}
        t = self._local(src, {"kind": "Captions", "fmt": b["fmt"], "quality": "burned in", "folder": self._out_folder(src, folder),
                              "burn": {"segments": segs, "style": media.clean_style(style), "opts": b, "edit": ed}}, "burn", os.path.basename(src))
        t.req = ("burn", {"path": src, "segments": segs, "style": t.opts["burn"]["style"], "opts": b, "edit": ed})
        if not queue:
            return [t]
        with self.lock:
            self.tasks.append(t)
        return {"id": t.id}

    def speech_prepare(self, model="base", fresh=False):
        """Downloads the speech model in the background, so pressing Get clips does not wait for it."""
        model = model if model in media.MODELS or model == "en" else "base"
        st = media.engine_status(MODEL_DIR)
        if model == "en" and st.get("engine") != "sherpa":
            model = "base"
        if not st["installed"] or media.TRANSCRIBER:
            return {"state": "no_engine"}
        if fresh and self.model_job.get("state") != "busy":
            shutil.rmtree(media.speech_folder(MODEL_DIR, model), ignore_errors=True)
            st = media.engine_status(MODEL_DIR)
        if st["models"].get(model) and not fresh:
            return {"state": "ready"}
        with self.lock:
            if self.model_job.get("state") == "busy":
                return dict(self.model_job)
            self.model_job = {"state": "busy", "detail": "Starting the download", "model": model}

        def run():
            try:
                media.ensure_model(model, MODEL_DIR, lambda m: self.model_job.__setitem__("detail", m))
                self.model_job = {"state": "ready", "model": model}
            except Exception as ex:
                msg, _fix = friendly_error(ex)
                log(f"speech model download failed: {str(ex)[:600]}")
                self.model_job = {"state": "error", "msg": msg, "model": model}
        threading.Thread(target=run, daemon=True).start()
        return dict(self.model_job)

    # ---- the editor: pictures and sound for the timeline, a copy that plays, and the saved draft
    def sub_wave(self, path):
        src = media.clean_media_path(path, media.MEDIA_EXT, EXTRA_FORBIDDEN)
        ff = media.tool("ffmpeg")
        return {"wave": media.waveform(ff, src) if ff else "", "step": 0.05}

    def sub_strip(self, path):
        src = media.clean_media_path(path, media.VIDEO_EXT, EXTRA_FORBIDDEN)
        ff = media.tool("ffmpeg")
        return media.filmstrip(ff, src, media.probe(src)) if ff else {"image": "", "n": 0}

    def sub_proxy(self, path):
        """Starts (or reports on) the small copy used to play a file the page cannot play."""
        src = media.clean_media_path(path, media.VIDEO_EXT, EXTRA_FORBIDDEN)
        ff = media.tool("ffmpeg")
        if not ff:
            raise RuntimeError("FFmpeg is missing")
        st = os.stat(src)
        key = hashlib.sha256(f"{src}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()[:24]
        out = os.path.join(APP_DIR, "previews", key + ".mp4")
        if os.path.isfile(out):
            return {"state": "ready", "file": out}
        with self.lock:
            job = self.__dict__.setdefault("proxies", {}).get(key)
            if job and job["state"] == "busy":
                return dict(job)
            if job and job["state"] == "error":
                self.proxies.pop(key)
                return dict(job)
            job = self.proxies[key] = {"state": "busy", "progress": 0.0}

        def run():
            tmp = out[:-4] + ".part.mp4"
            try:
                os.makedirs(os.path.dirname(out), exist_ok=True)
                olds = sorted((os.path.join(os.path.dirname(out), f) for f in os.listdir(os.path.dirname(out))), key=os.path.getmtime)
                for old in olds[:-5]:      # only the last few are kept
                    os.remove(old)
                media.make_proxy(ff, src, tmp, media.probe(src), lambda p, _s="": job.__setitem__("progress", p), lambda: False)
                os.replace(tmp, out)
                job["state"] = "ready"
            except Exception as ex:  # noqa: BLE001 - the editor then works with still pictures
                log(f"preview copy failed: {str(ex)[:300]}")
                job.update(state="error", msg="This video cannot be played here. You can still edit it with still pictures.")
        threading.Thread(target=run, daemon=True).start()
        return dict(job)

    def _drafts(self):
        """Unfinished subtitle work, newest first: [(file, draft)]. Work on a video that is not there now is left out, not deleted."""
        out = []
        d = os.path.join(APP_DIR, "subtitle-drafts")
        files = [os.path.join(d, x) for x in os.listdir(d) if x.endswith(".json")] if os.path.isdir(d) else []
        for f in files + [os.path.join(APP_DIR, "subtitle-draft.json")]:      # the last one: where older versions kept their only draft
            x = load_json(f, {}) if os.path.isfile(f) else {}
            if isinstance(x, dict) and isinstance(x.get("path"), str) and isinstance(x.get("segs"), list):
                out.append((f, x))
        out.sort(key=lambda t: -float(t[1].get("time") or 0))
        return out

    def sub_draft(self, data=None, which="", clear=False):
        """Every edit is kept on this computer, one for each video (the last 12), so a closed window or a power cut never loses work."""
        d = os.path.join(APP_DIR, "subtitle-drafts")
        if data is None or clear:
            all_ = self._drafts()
            if clear:
                for f, x in all_:
                    if x["path"] == which or not which:
                        os.remove(f)
                return {"ok": True}
            here = [x for _, x in all_ if not x["path"] or os.path.isfile(x["path"])]
            one = next((x for x in here if x["path"] == which), None) if which else (here[0] if here else None)
            return {"draft": one, "drafts": [{"path": x["path"], "n": len(x["segs"]), "time": x.get("time") or 0} for x in here if x["path"]]}
        if not self.settings.get("save_history", True):
            return {"ok": False}
        path = media.clean_media_path(data.get("path"), media.MEDIA_EXT, EXTRA_FORBIDDEN) if data.get("path") else ""
        ed = data.get("edit") if isinstance(data.get("edit"), dict) else {}
        try:
            ed = media.clean_edit(ed)
        except ValueError:
            ed = media.clean_edit({})
        os.makedirs(d, exist_ok=True)
        f = os.path.join(d, hashlib.sha256(path.encode("utf-8", "surrogatepass")).hexdigest()[:24] + ".json")
        save_json(f, {"path": path, "segs": media.normalize_segments(data.get("segs")), "style": media.clean_style(data.get("style")), "edit": ed, "time": time.time()})
        for old, x in self._drafts()[12:]:
            os.remove(old)
        for old, x in self._drafts():
            if old != f and x["path"] == path:
                os.remove(old)
        return {"ok": True}

    def sub_engine(self):
        return {**media.engine_status(MODEL_DIR), "model_job": dict(self.model_job), "libass": libass_ok(), "ffmpeg": bool(media.tool("ffmpeg")),
                "frozen": FROZEN}

    def run_burn(self, t):
        o, b = t.opts, t.opts["burn"]
        ff = self._ready(t, "Reading the video")
        info = media.probe(t.src)
        if not info.get("has_video"):
            raise ValueError("Captions can only be added to a video file.")
        os.makedirs(o["folder"], exist_ok=True)
        out = media.unique_path(o["folder"], media.safe_stem(t.src), " (captions)" if b["segments"] else " (edited)", "." + b["opts"]["fmt"].lower())
        tmp = media.half(out)
        try:
            media.burn(ff, t.src, tmp, info, b["segments"], b["style"], b["opts"], self._prog(t, "Adding captions"), lambda: t.cancel, b.get("edit"))
            os.replace(tmp, out)
        except BaseException:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise
        self._finish_local(t, out)

    def run_transcribe(self, t):
        s = t.opts["sub"]
        ff = self._ready(t, "Preparing the audio")
        info = media.probe(t.src)
        if not info.get("has_audio"):
            raise ValueError("This file has no audio to listen to.")
        tmp = tempfile.mkdtemp(prefix="grabhawk_")
        try:
            wav = os.path.join(tmp, "a.wav")
            media.extract_audio(ff, t.src, wav, info.get("duration") or 0, self._prog(t, "Preparing the audio", 0, 0.1), lambda: t.cancel)
            words, lang = media.transcribe(wav, s["language"], s["task"], s["model"], s["prompt"], self._prog(t, "Listening", 0.1, 0.9),
                                           lambda: t.cancel, MODEL_DIR, lambda m: setattr(t, "detail", m))
            if not words:
                raise ValueError("No speech was found in this file.")
            t.result = {"segments": media.make_chunks(words, max_words=s["words"]), "words": words, "language": lang or "", "duration": info.get("duration") or 0}
            t.status, t.progress, t.speed, t.eta, t.detail = "Done", 1.0, 0, None, f"{len(t.result['segments'])} captions"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
