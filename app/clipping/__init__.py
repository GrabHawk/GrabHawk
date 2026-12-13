"""Clipping: OmniGrab's clip studio (engine/), run inside OmniGrab.

Its pipeline, layouts, captions, creators, live recording, posting and its own screen. OmniGrab starts it on this
computer's own address and shows its screen on the Clips page.

What OmniGrab sets for it, before it is imported (it reads its settings once, at import):
- sign-in off (one person, this computer), address 127.0.0.1 only
- its data folder: ~/.omnigrab/clipping (movable from Clip settings, Storage)
- the speech model folder OmniGrab already uses, so the 480 MB model is downloaded once for both
- the ffmpeg OmniGrab found, and no separate update notices
- the one OmniGrab page that may show it in a frame
"""
import os
import socket
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CK_DIR = os.path.join(HERE, "engine")
PORTS = range(8765, 8776)      # The clip studio's own port first, so its saved account sign-ins keep working

state = {"port": 0, "error": "", "ready": False, "missing": ""}
_args = {}
_server = None


def _free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def url(path="/app"):
    return f"http://127.0.0.1:{state['port']}{path}" if state["port"] else ""


def start(app_dir, model_dir, frame_origin, ffmpeg="", log=print, pick_folder=None):
    """Start the clip studio in the background. Returns at once; state says when it is up or why it is not."""
    _args.update(app_dir=app_dir, model_dir=model_dir, frame_origin=frame_origin, ffmpeg=ffmpeg, log=log, pick_folder=pick_folder)
    state.update(error="", missing="", ready=False)
    port = next((p for p in PORTS if _free(p)), 0)
    if not port:
        state["error"] = "Ports 8765 to 8775 are all in use. Close the other OmniGrab window, then start OmniGrab again."
        return
    state["port"] = port
    data = os.path.join(app_dir, "clipping")
    os.makedirs(data, exist_ok=True)
    env = {
        "OMNICLIP_ACCOUNTS": "0", "OMNICLIP_HOST": "127.0.0.1", "OMNICLIP_PORT": str(port),
        "OMNICLIP_PUBLIC_URL": f"http://127.0.0.1:{port}",
        "OMNICLIP_DEFAULT_DATA": data, "OMNICLIP_STORAGE_FILE": os.path.join(data, "storage.json"),
        "OMNICLIP_MODELS": os.path.join(model_dir, "sherpa"),
        "OMNICLIP_UPDATE_CHECK": "0", "OMNICLIP_OPEN_BROWSER": "0", "OMNICLIP_AUTO_RELOAD": "0",
        "OMNICLIP_FRAME_ANCESTORS": frame_origin, "OMNICLIP_EARN_ONLY": "0",
        "OMNICLIP_FETCH_MODEL": "0",  # the 480 MB speech model only when the first clips are made, never just for opening OmniGrab
    }
    if ffmpeg:
        env["OMNICLIP_FFMPEG_DIR"] = os.path.dirname(ffmpeg)
    for k, v in env.items():
        os.environ[k] = v
    threading.Thread(target=_run, args=(log, pick_folder), daemon=True, name="omniclip").start()


def _run(log, pick_folder=None):
    global _server
    try:
        if CK_DIR not in sys.path:
            sys.path.insert(0, CK_DIR)
        import uvicorn
        from studio import server as ck   # noqa: E402 - settings above must be in place first
        from studio import storage
        if pick_folder:
            storage.PICKER = lambda: pick_folder("")
        cfg = uvicorn.Config(ck.app, host="127.0.0.1", port=state["port"], log_level="warning", backlog=256)
        _server = uvicorn.Server(cfg)
        threading.Thread(target=_mark_ready, daemon=True).start()
        _server.run()
        if not state["ready"]:
            state["error"] = "The clip studio stopped while starting. See omnigrab.log."
    except ModuleNotFoundError as ex:   # a part it needs (fastapi, uvicorn, ...) is not installed yet: the Clips page offers to install it
        state["missing"] = (ex.name or str(ex)).split(".")[0][:60]
        state["error"] = f"The clip studio needs a part that is not installed yet ({state['missing']})."
        log(f"clipping: {state['error']}")
    except BaseException as ex:   # noqa: BLE001 - SystemExit from its settings too: shown on the Clips page
        state["error"] = f"The clip studio could not start: {type(ex).__name__}: {str(ex).strip()[:300]}"
        log(f"clipping: {state['error']}")


def _mark_ready():
    import urllib.request
    for _ in range(240):
        try:
            urllib.request.urlopen(url("/healthz"), timeout=2)  # nosec B310 - our own 127.0.0.1 address
            state["ready"] = True
            return
        except Exception:  # noqa: BLE001 - still starting
            time.sleep(0.5)


def busy():
    """Is the clip studio making clips or recording a stream right now? Then OmniGrab stays open in the background."""
    if not state["ready"]:
        return False
    try:
        from studio import jobs, live
        working = any(j.get("status") in ("queued", "running") for j in list(jobs._jobs.values()))
        return working or bool(live.active())
    except Exception:  # noqa: BLE001
        return False


def restart():
    """Try again after the missing parts were installed (only when it never started)."""
    if state["ready"] or not _args:
        return
    for name in [m for m in list(sys.modules) if m == "studio" or m.startswith("studio.")]:
        sys.modules.pop(name, None)   # a half-imported copy from the failed start
    start(**_args)


def public():
    return {"port": state["port"], "ready": state["ready"], "error": state["error"], "missing": state["missing"], "url": url("/app")}


# ---------------------------------------------------------------- one AI key for the whole app
# The key set in Clips > Clip settings > AI also translates OmniGrab into a new language (Settings > Another language).
AI_CFG = {"provider": "clipstudio", "model": "", "key": "", "url": ""}
AI_BASES = {"clipstudio": ""}
_PAIRS = {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {"k": {"type": "STRING"}, "v": {"type": "STRING"}}, "required": ["k", "v"]}}
_INFO = {"type": "OBJECT", "properties": {"native_name": {"type": "STRING"}, "rtl": {"type": "BOOLEAN"}, "bcp47": {"type": "STRING"}},
         "required": ["native_name", "rtl", "bcp47"]}


def ai_ready():
    if not state["ready"]:
        return False
    try:
        from studio import ai
        return ai.ready()
    except Exception:  # noqa: BLE001
        return False


def ai_lines(lines, mode, lang="", hint="", timeout=120):
    """Subtitle Studio's AI helper: fixes wrongly heard words in caption lines, or translates them.
    Only the caption text is sent (never the video or sound). Lines the AI skips stay as they were."""
    from studio import ai
    model = (ai.models() or [""])[0]
    out = [str(x) for x in lines]
    for i in range(0, len(out), 60):
        chunk = out[i:i + 60]
        listing = "\n".join(f"{i + j}: {t}" for j, t in enumerate(chunk))
        if mode == "translate":
            ask = (f"Translate each numbered subtitle line into {lang}. Keep each line short and natural for subtitles. "
                   "Keep names as they are. Do not merge, split or skip lines.")
        else:
            ask = ("These subtitle lines were written by speech recognition. Fix wrongly heard words, spelling and punctuation so they read "
                   "correctly. Keep the same language and the same writing system (Roman letters stay Roman, Urdu or Arabic script stays as it is). "
                   "Keep the meaning and about the same length. Do not merge, split or skip lines."
                   + (f" Names and special words in this video: {hint}." if hint else ""))
        ask += "\n\nLines:\n" + listing + '\n\nAnswer as a list: one object per line, {"k": the line number exactly as given, "v": the new text}.'
        pairs, _, _ = ai.call(model, ask, _PAIRS, timeout)
        if isinstance(pairs, dict):
            pairs = pairs.get("items", [])
        for p in pairs or []:
            if not isinstance(p, dict):
                continue
            try:
                k = int(str(p.get("k")).strip().rstrip(":"))
            except ValueError:
                continue
            v = str(p.get("v") or "").strip()
            if i <= k < i + len(chunk) and v:
                out[k] = v[:300]
    return out


def ai_post(base, key, body, timeout):
    """Stands in for an OpenAI-style call (what the language maker sends) and answers through the clip studio's AI."""
    import json
    from studio import ai
    text = "\n\n".join(str(m.get("content", "")) for m in body.get("messages", []))
    model = (ai.models() or [""])[0]
    if '"native_name"' in text:
        got, _, _ = ai.call(model, text, _INFO, timeout)
        got = got.get("items", got) if isinstance(got, dict) else got
    else:
        ask = text + ('\n\nAnswer as a list: one object per key, {"k": the key exactly as given, "v": its translation}.')
        pairs, _, _ = ai.call(model, ask, _PAIRS, timeout)
        if isinstance(pairs, dict):
            pairs = pairs.get("items", [])
        got = {str(p.get("k")): str(p.get("v")) for p in pairs or [] if isinstance(p, dict) and p.get("k")}
    return {"choices": [{"message": {"content": json.dumps(got, ensure_ascii=False)}}]}
