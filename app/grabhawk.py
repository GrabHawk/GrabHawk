"""
GrabHawk - download videos, audio, thumbnails and subtitles from YouTube,
Instagram, TikTok, Facebook, X/Twitter, Reddit, Vimeo, Twitch and 1000+ more sites,
convert files, make subtitles, and make clips (the clip studio, in clipping/).

Use it for your own content, Creative Commons content, or content you have
permission to download. Respect each site's terms and copyright law.

Where things are:
  core/        shared settings, helpers, security checks, media tools (ffmpeg), the job queue, AI helper, languages
  download/    downloading from links
  convert/     converting files
  subtitles/   Subtitle Studio and the speech engine
  clipping/    the clip studio
  posting/     connected YouTube / TikTok / Instagram accounts, captions and hashtags
  ui.html      the app's screen; this file runs the local server and opens the window

Setup:   pip install -r requirements.txt
FFmpeg:  winget install Gyan.FFmpeg
Run:     python app/grabhawk.py   (from the main GrabHawk folder)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # the feature folders next to this file


def _focus_window():
    """Bring an open GrabHawk window to the front (Windows). The click that started this process allows it."""
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        found = []
        proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def each(h, _):
            n = u.GetWindowTextLengthW(h)
            if n and u.IsWindowVisible(h):
                b = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(h, b, n + 1)
                if b.value.endswith("GrabHawk"):
                    found.append(h)
            return True
        u.EnumWindows(proto(each), 0)
        for h in found[:1]:
            if u.IsIconic(h):  # only when minimised: restoring a maximised or snapped window would shrink it
                u.ShowWindow(h, 9)  # SW_RESTORE
            u.SetForegroundWindow(h)
    except Exception:  # noqa: BLE001 - only a nicety
        return


def _running(mark):
    """Is GrabHawk open? The open one writes its process number in this file every second."""
    import time as _t
    try:
        if abs(_t.time() - os.path.getmtime(mark)) > 6:        # abs: a computer whose clock was put back
            return False
        with open(mark, "r", encoding="ascii") as f:
            pid = int(f.read(12) or 0)
        if pid <= 0 or pid == os.getpid():
            return False
        if not sys.platform.startswith("win"):
            os.kill(pid, 0)
            return True
        import ctypes
        k = ctypes.windll.kernel32
        k.OpenProcess.restype = ctypes.c_void_p
        h = k.OpenProcess(0x1000, False, pid)      # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        k.GetExitCodeProcess(ctypes.c_void_p(h), ctypes.byref(code))
        k.CloseHandle(ctypes.c_void_p(h))
        return code.value == 259                    # STILL_ACTIVE
    except (OSError, ValueError):
        return False


def _handoff():
    """The Windows right-click menu runs "GrabHawk.exe --convert MP3 <file>" or "GrabHawk.exe --open <file>".
    This runs before anything heavy loads: it leaves the job in ~/.grabhawk/inbox for GrabHawk to pick up.
    Returns True when this process can stop at once (GrabHawk is already open, or another click is starting it)."""
    import json as _j
    import secrets as _s
    import time as _t
    a = sys.argv[1:]
    if len(a) >= 3 and a[0] == "--convert":
        job = {"action": "convert", "fmt": a[1][:8], "path": a[2][:1000]}
    elif len(a) >= 2 and a[0] == "--open":
        job = {"action": "open", "path": a[1][:1000]}
    elif len(a) >= 2 and a[0] == "--link":
        # grabhawk://download?url=<link>&kind=video|audio, from the GrabHawk browser button. It only offers the link
        # in the app; nothing downloads until the person presses Download there.
        import urllib.parse as _u
        q = _u.parse_qs(_u.urlsplit(a[1][:4000]).query)
        url = (q.get("url") or [""])[0].strip()
        kind = (q.get("kind") or ["video"])[0]
        if not (url.lower().startswith(("http://", "https://")) and len(url) < 2000 and not any(c.isspace() for c in url)):
            return True
        job = {"action": "link", "url": url, "kind": kind if kind in ("video", "audio") else "video", "path": ""}
        _focus_window()
    elif not a:
        job = {"action": "show", "path": ""}     # opened again while it is already open: the same window comes back
    else:
        return False
    home = os.path.expanduser("~")
    base = os.path.join(home, ".omnigrab") if os.path.isdir(os.path.join(home, ".omnigrab")) and not os.path.exists(os.path.join(home, ".grabhawk")) else os.path.join(home, ".grabhawk")
    box = os.path.join(base, "inbox")
    os.makedirs(box, exist_ok=True)
    alive = _running(os.path.join(box, ".alive"))
    if job["action"] == "show":
        if not alive:
            # Opened twice in a row while it is still loading (nothing to see yet): one GrabHawk is enough. Two would
            # write over each other's history and settings.
            start = os.path.join(box, ".starting")
            try:
                if 0 <= _t.time() - os.path.getmtime(start) < 15:
                    return True
                os.remove(start)
            except OSError:
                pass
            try:
                os.close(os.open(start, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            except FileExistsError:
                return True
            except OSError:
                pass
            return False
        if sys.platform.startswith("win"):
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(-1)   # the open GrabHawk may come to the front
        _focus_window()
    name = f"{_t.time():.6f}-{_s.token_hex(4)}.json"
    with open(os.path.join(box, name + ".part"), "w", encoding="utf-8") as f:
        _j.dump(job, f)
    os.replace(os.path.join(box, name + ".part"), os.path.join(box, name))

    def fresh(p, secs):
        try:
            return _t.time() - os.path.getmtime(p) < secs
        except OSError:
            return False
    if alive:
        return True
    start = os.path.join(box, ".starting")
    for _ in range(2):
        try:
            os.close(os.open(start, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return False          # this click starts GrabHawk, which then reads the inbox
        except FileExistsError:
            if fresh(start, 40):
                return True       # another click is starting it right now
            try:
                os.remove(start)
            except OSError:
                pass
    return False


if __name__ == "__main__" and _handoff():
    sys.exit(0)

from core.app import *  # noqa: E402,F401,F403 - settings, helpers and tools
from core.queue import QueueBase  # noqa: E402
from download.jobs import DownloadJobs  # noqa: E402
from convert.jobs import ConvertJobs  # noqa: E402
from convert import formats as convert_formats  # noqa: E402
from convert import tools as convert_tools  # noqa: E402
from convert import ocr  # noqa: E402
from subtitles.jobs import SubtitleJobs  # noqa: E402
from core import update as appupdate  # noqa: E402 - new GrabHawk versions from GitHub Releases
from core import winicon  # noqa: E402 - the window's own icon on Windows
from core import awake  # noqa: E402 - no falling asleep in the middle of a job
from core import notify  # noqa: E402 - messages from the computer when a job ends in the background
from core import window  # noqa: E402 - GrabHawk's own window on Windows
from core import helpers  # noqa: E402 - copied links and the problem report
import clipping  # noqa: E402 - The clip studio, the whole clip studio (clipping/engine)


class Engine(DownloadJobs, ConvertJobs, SubtitleJobs, QueueBase):
    """Every kind of job GrabHawk runs, on one queue."""


engine = Engine()


TOKEN = secrets.token_urlsafe(32)      # sent by the page in the X-Token header
SESSION = secrets.token_urlsafe(32)    # HttpOnly + SameSite=Strict cookie, never readable by page scripts
PORT = 0
LAST_PING = time.time()
BYE = False
WINDOW = None          # the browser process that shows our window
THUMB_TYPES = ("image/jpeg", "image/png", "image/webp", "image/gif", "image/avif", "image/bmp")
SEC_HEADERS = {
    "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin", "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=(), serial=()",
    "Cache-Control": "no-store",
}
LOCK_CSP = "default-src 'none'; frame-ancestors 'none'"
STREAMS = {}          # random key -> a file the person chose (Subtitle Studio's player); newest last, at most 40
STREAM_TYPES = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm", ".mkv": "video/x-matroska",
                ".ogv": "video/ogg", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".wav": "audio/wav", ".flac": "audio/flac",
                ".ogg": "audio/ogg", ".opus": "audio/ogg", ".oga": "audio/ogg"}
SEEN_UI = False       # the page asked for its first state
SEEN_PAGE = 0.0       # when the window first got the page: its start-up screen matches the start-up picture, so that picture can close
INBOX = os.path.join(APP_DIR, "inbox")
INBOX_EVENTS = []     # what came in from the right-click menu, for the page (last 2 minutes)
INBOX_N = [0]
AI_LOCK = threading.Lock()


def stream_key(path):
    for k, v in STREAMS.items():
        if v == path:
            return k
    k = secrets.token_hex(16)
    STREAMS[k] = path
    while len(STREAMS) > 40:
        STREAMS.pop(next(iter(STREAMS)))
    return k


def inbox_event(kind, **kw):
    INBOX_N[0] += 1
    INBOX_EVENTS.append({"id": INBOX_N[0], "type": kind, "at": time.time(), **kw})
    cut = time.time() - 120
    INBOX_EVENTS[:] = [e for e in INBOX_EVENTS if e["at"] > cut][-30:]


def inbox_loop():
    """Jobs from the Windows right-click menu (see _handoff at the top). Also tells new clicks that GrabHawk is open."""
    os.makedirs(INBOX, exist_ok=True)
    first = True
    while True:
        try:
            with open(os.path.join(INBOX, ".alive"), "w") as f:
                f.write(str(os.getpid()))
            if first:
                first = False
                try:
                    os.remove(os.path.join(INBOX, ".starting"))
                except OSError:
                    pass
            names = sorted(n for n in os.listdir(INBOX) if n.endswith(".json"))[:100]
            opens, conv = [], {}
            for n in names:
                fp = os.path.join(INBOX, n)
                try:
                    with open(fp, "r", encoding="utf-8") as f:
                        job = json.loads(f.read(4096))
                except (OSError, ValueError):
                    job = {}
                try:
                    os.remove(fp)
                except OSError:
                    pass
                if not isinstance(job, dict) or not isinstance(job.get("path"), str):
                    continue
                if job.get("action") == "show":
                    show_window()
                    continue
                if job.get("action") == "link":
                    u = str(job.get("url") or "")
                    if re.fullmatch(r"https?://[^\s<>\"']{3,1990}", u, re.I):
                        inbox_event("link", url=u, mode="audio" if job.get("kind") == "audio" else "video")
                    continue
                if job.get("action") == "open":
                    opens.append(job["path"])
                elif job.get("action") == "convert" and re.fullmatch(r"[A-Z0-9]{2,6}", str(job.get("fmt") or "")):
                    conv.setdefault(job["fmt"], []).append(job["path"])
            if opens and window.HIDDEN:
                show_window()
            if opens:
                inbox_event("open", paths=opens[:50])
            for fmt, paths in conv.items():
                for p in paths[:50]:
                    try:
                        engine.add_convert([p], {"fmt": fmt, "same_folder": True})
                        inbox_event("queued", fmt=fmt, name=os.path.basename(p))
                    except Exception as ex:
                        msg, _fix = friendly_error(ex)
                        inbox_event("error", fmt=fmt, name=os.path.basename(p), msg=msg)
        except Exception as ex:
            log(f"inbox: {type(ex).__name__}: {ex}")
        time.sleep(1)


# ------------------------------------------------------------------ http
class Handler(BaseHTTPRequestHandler):
    server_version = "GrabHawk"
    sys_version = ""
    timeout = 30  # drop slow or stalled connections

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json", csp=LOCK_CSP, cookie=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", csp)
        for k, v in SEC_HEADERS.items():
            self.send_header(k, v)
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(body)

    def _guard(self):
        """Blocks DNS-rebinding (Host) and cross-site requests (Origin / Sec-Fetch-Site)."""
        host = (self.headers.get("Host") or "").lower()
        if host not in (f"127.0.0.1:{PORT}", f"localhost:{PORT}"):
            self._send(403, {"error": "bad host"})
            return False
        sfs = self.headers.get("Sec-Fetch-Site")
        if sfs and sfs not in ("same-origin", "none"):
            self._send(403, {"error": "cross-site request blocked"})
            return False
        org = self.headers.get("Origin")
        if org and org not in (f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"):
            self._send(403, {"error": "bad origin"})
            return False
        return True

    def _cookie_ok(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "og_session":
                try:
                    return secrets.compare_digest(v, SESSION)
                except TypeError:
                    return False
        return False

    def _authed(self, need_token=True):
        ok = self._cookie_ok()
        if ok and need_token:
            try:
                ok = secrets.compare_digest(self.headers.get("X-Token") or "", TOKEN)
            except TypeError:
                ok = False
        if not ok:
            self._send(401, {"error": "unauthorized"})
        return ok

    def do_GET(self):
        if not self._guard():
            return
        path = urllib.parse.urlparse(self.path).path
        if path == "/":
            try:
                with open(os.path.join(RES_DIR, "ui.html"), "r", encoding="utf-8") as f:
                    raw = f.read()
                nonce = secrets.token_urlsafe(16)
                html = raw.replace("__TOKEN__", TOKEN).replace("__NONCE__", nonce)
                csp = (f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'self' 'unsafe-inline'; "
                       "img-src 'self' data:; media-src 'self'; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; "
                       "form-action 'none'; frame-ancestors 'none'"
                       + "; frame-src " + " ".join(f"http://127.0.0.1:{p}" for p in clipping.PORTS))
                self._send(200, html, "text/html; charset=utf-8", csp=csp,
                           cookie=f"og_session={SESSION}; HttpOnly; SameSite=Strict; Path=/")
                global SEEN_PAGE
                SEEN_PAGE = SEEN_PAGE or time.time()
            except Exception:
                self._send(500, "The app files are incomplete. Please re-download GrabHawk.", "text/plain")
            return
        if path in ("/favicon.ico", "/icon-32.png", "/icon-192.png", "/icon-512.png"):   # the window and taskbar icon
            name = "icon.ico" if path == "/favicon.ico" else path[1:]
            try:
                with open(os.path.join(RES_DIR, "assets", name), "rb") as f:
                    self._send(200, f.read(), "image/x-icon" if name.endswith("ico") else "image/png")
            except OSError:
                self._send(404, {"error": "not found"})
            return
        if path == "/capfont":   # a caption font, for the preview on the page: only the ones that come with GrabHawk
            fp = media.font_file((urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("f") or [""])[0])
            if fp:
                with open(fp, "rb") as f:
                    self._send(200, f.read(), "font/ttf")
            else:
                self._send(404, {"error": "not found"})
            return
        if path == "/api/thumb":
            if self._authed(need_token=False):
                self.thumb()
            return
        if path == "/api/lthumb":
            if self._authed(need_token=False):
                tid = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id") or [""])[0]
                fp = os.path.join(THUMB_DIR, tid + ".jpg")
                if re.fullmatch(r"[0-9a-f]{24}", tid) and os.path.isfile(fp):
                    with open(fp, "rb") as f:
                        self._send(200, f.read(), "image/jpeg", csp="default-src 'none'; sandbox")
                else:
                    self._send(404, {"error": "no thumbnail"})
            return
        if path == "/api/media":   # Subtitle Studio's player: only files the person chose in the app, by a random key
            if self._authed(need_token=False):
                k = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("k") or [""])[0]
                p = STREAMS.get(k) if re.fullmatch(r"[0-9a-f]{32}", k) else None
                if p and os.path.isfile(p):
                    self.stream(p)
                else:
                    self._send(404, {"error": "not found"})
            return
        if not self._authed():
            return
        if path == "/api/state":
            global SEEN_UI
            SEEN_UI = True
            st = engine.state((urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("h") or [""])[0])
            st["inbox"] = [dict(e) for e in INBOX_EVENTS]
            st["office"] = bool(convert_formats.office())
            st["sevenzip"] = bool(convert_formats.sevenzip())
            st["ai_ready"] = clipping.ai_ready()
            st["native"] = window.HWND != 0
            self._send(200, st)
        else:
            self._send(404, {"error": "not found"})




    def stream(self, p):
        """Sends a local video or sound file to the page's player, in pieces (Range requests), so it can seek."""
        size = os.path.getsize(p)
        m = re.match(r"^bytes=(\d*)-(\d*)$", (self.headers.get("Range") or "").strip())
        code, a, b = 200, 0, size - 1
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                a, b = int(m.group(1)), int(m.group(2)) if m.group(2) else size - 1
            else:
                a, b = max(0, size - int(m.group(2))), size - 1
            b = min(b, size - 1)
            if a >= size or a > b:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            code = 206
        ext = os.path.splitext(p)[1].lower()
        ctype = STREAM_TYPES.get(ext, "application/octet-stream")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(b - a + 1))
        self.send_header("Accept-Ranges", "bytes")
        if code == 206:
            self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
        self.send_header("Content-Security-Policy", "default-src 'none'; sandbox")
        for k, v in SEC_HEADERS.items():
            self.send_header(k, v)
        self.end_headers()
        try:
            with open(p, "rb") as f:
                f.seek(a)
                left = b - a + 1
                while left > 0:
                    chunk = f.read(min(262144, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError):
            pass

    def thumb(self):
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        try:
            data, ctype = sec.safe_fetch((qs.get("u") or [""])[0], 6_000_000, timeout=10)
            if ctype not in THUMB_TYPES:
                raise sec.ValidationError("not an image")
            self._send(200, data, ctype, csp="default-src 'none'; sandbox")
        except Exception:
            self._send(404, {"error": "no thumbnail"})

    def do_POST(self):
        if not self._guard():
            return
        path = urllib.parse.urlparse(self.path).path
        # the page-close beacon cannot send custom headers, so it is accepted on the cookie alone
        if not self._authed(need_token=path != "/api/bye"):
            return
        if not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
            self._send(415, {"error": "JSON only"})
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._send(400, {"error": "bad length"})
            return
        if n < 0 or n > MAX_BODY:
            self._send(413, {"error": "request too large"})
            return
        try:
            data = json.loads(self.rfile.read(n) or b"{}") if n else {}
        except ValueError:
            self._send(400, {"error": "bad json"})
            return
        if not isinstance(data, dict):
            self._send(400, {"error": "bad request"})
            return
        try:
            res = self.route(path, data)
        except (KeyError, TypeError, AttributeError):
            self._send(400, {"error": "Invalid request."})
            return
        except Exception as e:
            msg, fix = friendly_error(e)
            self._send(400, {"error": msg, "fix": fix, "raw": ANSI_RE.sub("", str(e)).strip()[:600]})
            return
        self._send(200, res)

    @staticmethod
    def _id(d):
        try:
            return int(d.get("id"))
        except (TypeError, ValueError):
            raise ValueError("Invalid request.")

    def ytdlp_now(self):
        try:
            r = ytdlp_live.fetch(YTDLP_VERSION, log, force=True)
        except Exception as ex:  # noqa: BLE001
            log(f"yt-dlp update: {type(ex).__name__}: {ex}")
            return {"ok": False, "msg": "The update failed. Check your internet connection."}
        if r.get("restart"):
            return {"ok": True, "msg": f"yt-dlp {r['version']} is ready. Restart GrabHawk to use it."}
        return {"ok": r.get("ok", False), "msg": "yt-dlp is already the newest version." if r.get("ok") else r.get("msg", "The update failed.")}

    def route(self, path, d):
        global LAST_PING, BYE
        e = engine
        if path == "/api/ping":
            LAST_PING, BYE = time.time(), False
            notify.heard(d, sec.clean_text)
        elif path == "/api/bye":
            BYE = True
            LAST_PING = time.time()
        elif path == "/api/quit":
            threading.Timer(0.4, lambda: os._exit(0)).start()
        elif path == "/api/update_check":
            # A newer GrabHawk on GitHub Releases? The page asks on start (once a day) and from Settings.
            if not d.get("force") and not e.settings.get("app_updates", True):
                return {"ok": True, "enabled": False, "available": False}
            r = appupdate.check(force=bool(d.get("force")))
            skip = str(e.settings.get("skip_version") or "")
            return dict(r, skipped=bool(not d.get("force") and r.get("latest") and r.get("latest") == skip))
        elif path == "/api/update_skip":
            v = str(d.get("version") or "")[:40]
            e.settings["skip_version"] = v if appupdate.VER_RE.match(v) else ""
            save_json(SETTINGS_FILE, e.settings)
        elif path == "/api/update_install":
            return appupdate.install(log, lambda: os._exit(0))
        elif path == "/api/update_status":
            return appupdate.status()
        elif path == "/api/update_open":
            info = appupdate.build_info()
            if not info["repo"]:
                return {"ok": False}
            import webbrowser
            return {"ok": bool(webbrowser.open(f"https://github.com/{info['repo']}/releases/latest"))}
        elif path == "/api/ext_folder":
            here = os.path.dirname(sys.executable) if FROZEN else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            p = os.path.join(here, "browser-extension" if FROZEN else "extension")
            return {"ok": open_path(p), "path": p}
        elif path == "/api/clipboard":
            if not e.settings.get("clip_watch", True):
                return {"url": ""}
            return {"url": helpers.clipboard_link()}
        elif path == "/api/report":
            tools = {"ffmpeg": bool(media.tool("ffmpeg")), "deno": bool(shutil.which("deno")),
                     "office": bool(convert_formats.office())}
            return {"text": helpers.problem_report(APP_VERSION, YTDLP_VERSION, LOG_FILE, e.settings, tools, str(d.get("note") or "")[:2000])}
        elif path == "/api/report_send":
            text = helpers.hide_secrets(str(d.get("text") or "")[:20000])
            try:
                with open(os.path.join(APP_DIR, "problem-report.txt"), "w", encoding="utf-8") as f:
                    f.write(text)
            except OSError:
                pass
            repo = appupdate.build_info().get("repo") or "GrabHawk/GrabHawk"
            body = text if len(text) < 6000 else text[:6000] + "\n\n(cut short; the full text is in ~/.grabhawk/problem-report.txt)"
            url = (f"https://github.com/{repo}/issues/new?" +
                   urllib.parse.urlencode({"title": "Problem: " + (text.split("\n", 2)[1].strip()[:80] or "something went wrong"), "body": body}))
            import webbrowser
            return {"ok": bool(webbrowser.open(url))}
        elif path == "/api/clipping":
            return clipping.public()
        elif path == "/api/clipping_install":
            # The clip studio's parts (fastapi, uvicorn, SQLAlchemy, ...) from requirements.txt, then it is started again.
            if FROZEN:
                return {"ok": False, "msg": "This app was built without the clip studio parts. Make it again with 'Install on Windows', 'Install on Mac' or 'Install on Linux' in the GrabHawk folder."}
            req = os.path.join(BASE_DIR if FROZEN else os.path.dirname(BASE_DIR), "requirements.txt")   # the main folder
            if not os.path.isfile(req):
                return {"ok": False, "msg": "requirements.txt is missing from the GrabHawk folder. Download GrabHawk again."}
            base = [sys.executable, "-m", "pip", "install", "-U", "-q", "--no-input", "--disable-pip-version-check"]
            flags = 0x08000000 if WIN else 0
            r = subprocess.run(base + ["--only-binary=:all:", "-r", req], capture_output=True, text=True, timeout=1800, creationflags=flags)
            if r.returncode:
                log(f"clip studio install (wheels only) failed: {(r.stderr or r.stdout or '')[-800:]}")
                r = subprocess.run(base + ["-r", req], capture_output=True, text=True, timeout=1800, creationflags=flags)
            importlib.invalidate_caches()
            if r.returncode:
                tail = (r.stderr or r.stdout or "").strip().splitlines()
                log(f"clip studio install failed: {(r.stderr or r.stdout or '')[-1500:]}")
                return {"ok": False, "msg": "The install failed: " + (tail[-1][:200] if tail else "check your internet connection.")}
            clipping.restart()
            return {"ok": True, "msg": "Installed. Starting the clip studio…"}
        elif path == "/api/clip_from":   # a finished file goes to the clip studio by a one-time key; the studio's page never sees its path
            return clipping.hand_file(d.get("path"))
        elif path == "/api/clipping_open":
            # A link clicked inside the clip studio: websites and account sign-ins open in the computer's browser.
            url = str(d.get("url") or "").strip()
            ck = f"http://127.0.0.1:{clipping.state['port']}/oauth/"
            ok = (len(url) <= 2000 and not any(ch in url for ch in "\r\n\t \\")
                  and (re.match(r"^https://[A-Za-z0-9.-]+(:\d+)?(/|$)", url) or
                       (clipping.state["port"] and re.match(re.escape(ck) + r"(youtube|tiktok|instagram)/start/?$", url))))
            import webbrowser
            return {"ok": bool(ok) and bool(webbrowser.open(url))}
        elif path == "/api/info":
            if not HEAVY.acquire(blocking=False):
                raise ValueError("GrabHawk is busy. Try again in a moment.")
            try:
                return e.info(d["url"], bool(d.get("playlist")))
            finally:
                HEAVY.release()
        elif path == "/api/playlist":
            if not HEAVY.acquire(blocking=False):
                raise ValueError("GrabHawk is busy. Try again in a moment.")
            try:
                return e.playlist(d.get("url", ""))
            finally:
                HEAVY.release()
        elif path == "/api/add":
            return e.add(d.get("urls"), d.get("opts", {}), bool(d.get("start")))
        elif path == "/api/lang_pack":
            pk = langpk.packs(LANG_DIRS).get(str(d.get("code") or ""))
            if not pk:
                raise ValueError("This language is not installed.")
            return pk
        elif path == "/api/lang_make":
            # one AI key for the whole app: the one set in Clips > Clip settings > AI
            if not clipping.ai_ready():
                return {"ok": False, "msg": "Add an AI key first: Clips > Clip settings > AI."}
            with LANG_MAKE_LOCK:
                if langpk.MAKE["state"] == "running":
                    return {"ok": False, "msg": "A language is already being made."}
                langpk.MAKE.update(state="running", done=0, total=0, msg="", code="")
            name = sec.clean_text(d.get("name"), 40)

            def work():
                try:
                    code = langpk.make_pack(name, langpk.load_master(LANG_DIRS), clipping.AI_CFG, LANG_DIRS[1], clipping.ai_post, clipping.AI_BASES,
                                          lambda a, b: langpk.MAKE.update(done=a, total=b))
                    langpk.MAKE.update(state="done", code=code, msg="")
                except Exception as ex:
                    langpk.MAKE.update(state="error", msg=str(ex)[:200])
            threading.Thread(target=work, daemon=True).start()
            return {"ok": True}
        elif path == "/api/lang_make_status":
            return dict(langpk.MAKE)
        elif path == "/api/lang_remove":
            code = str(d.get("code") or "")
            if not code.startswith("xx-") or not langpk.CODE_RE.match(code):
                raise ValueError("Only languages you made can be removed.")
            p = os.path.join(LANG_DIRS[1], code + ".json")
            if os.path.isfile(p):
                os.remove(p)
            return {"ok": True}
        elif path == "/api/pick_files":
            return {"paths": pick_files(sec.clean_text(d.get("kind", "media"), 10), bool(d.get("multi")))}
        elif path == "/api/media_info":
            p = media.clean_media_path(d.get("path"), media.MEDIA_EXT, EXTRA_FORBIDDEN)
            i = media.probe(p)
            i.update(name=os.path.basename(p), path=p, options=media.convert_options(i, p),
                     thumb=e.local_thumb(p) if i.get("has_video") else "", stream=stream_key(p),
                     plays=os.path.splitext(p)[1].lower() in STREAM_TYPES)
            return i
        elif path == "/api/convert_info":
            return e.convert_info(d.get("path"))
        elif path == "/api/office_install":
            # LibreOffice (free) turns documents into PDF, Word and more. Installed the same way as FFmpeg.
            if WIN:
                ok = run_in_console(["winget", "install", "-e", "--id", "TheDocumentFoundation.LibreOffice",
                                     "--accept-source-agreements", "--accept-package-agreements"])
                return {"ok": ok, "msg": "A window will install LibreOffice. When it finishes, choose your file again." if ok
                        else "Install LibreOffice from libreoffice.org, then choose your file again."}
            import webbrowser
            webbrowser.open("https://www.libreoffice.org/download/download-libreoffice/")
            return {"ok": True, "msg": "Install LibreOffice from the page that opened, then choose your file again."}
        elif path == "/api/sevenzip_install":
            # 7-Zip (free) opens 7Z and RAR archives and makes 7Z ones. ZIP and TAR need nothing.
            if WIN:
                ok = run_in_console(["winget", "install", "-e", "--id", "7zip.7zip", "--accept-source-agreements", "--accept-package-agreements"])
                return {"ok": ok, "msg": "A window will install 7-Zip. When it finishes, choose your file again." if ok
                        else "Install 7-Zip from 7-zip.org, then choose your file again."}
            import webbrowser
            webbrowser.open("https://www.7-zip.org/download.html")
            return {"ok": True, "msg": "Install 7-Zip (p7zip on Linux) from the page that opened, then choose your file again."}
        elif path == "/api/ocr":
            # Tesseract (free) reads the words in scans. Installed the same way as FFmpeg.
            if not d.get("install"):
                return {"ready": bool(ocr.program())}
            if WIN:
                ok = run_in_console(["winget", "install", "-e", "--id", "UB-Mannheim.TesseractOCR", "--accept-source-agreements", "--accept-package-agreements"])
                return {"ok": ok, "msg": "A window will install Tesseract. When it finishes, press Start." if ok
                        else "Install Tesseract from github.com/UB-Mannheim/tesseract/wiki, then press Start."}
            import webbrowser
            webbrowser.open("https://tesseract-ocr.github.io/tessdoc/Installation.html")
            return {"ok": True, "msg": "Install Tesseract (Mac: brew install tesseract, Linux: sudo apt install tesseract-ocr), then press Start."}
        elif path == "/api/sub_ai":
            # "Use AI for better results": fix wrongly heard words, or translate. Uses the AI key from Clip settings.
            if not clipping.ai_ready():
                return {"ok": False, "msg": "Add an AI key first: Clips > Clip settings > AI."}
            segs = media.normalize_segments(d.get("segments"))
            if not segs:
                raise ValueError("There are no captions yet.")
            if not AI_LOCK.acquire(blocking=False):
                raise ValueError("The AI helper is already working. Try again in a moment.")
            try:
                mode = "translate" if d.get("mode") == "translate" else "fix"
                new = clipping.ai_lines([s["text"] for s in segs], mode, sec.clean_text(d.get("lang"), 40) or "English",
                                        sec.clean_text(d.get("hint"), 200))
            finally:
                AI_LOCK.release()
            for s, t in zip(segs, new):
                t = media.clean_caption_text(t)
                if t and t != s["text"]:
                    s["text"], s["words"] = t, media.words_from_text(t, s["start"], s["end"])
            return {"ok": True, "segments": segs}
        elif path == "/api/convert_add":
            return e.add_convert_items(d.get("items")) if "items" in d else e.add_convert(d.get("files"), d.get("opts", {}))
        elif path == "/api/tool":
            return e.add_tool(d)
        elif path == "/api/sub_engine":
            return e.sub_engine()
        elif path == "/api/speech_prepare":
            return e.speech_prepare(d.get("model") or "base", bool(d.get("fresh")))
        elif path == "/api/install_vcredist":
            if not WIN:
                return {"ok": False}
            return {"ok": run_in_console(["winget", "install", "-e", "--id", "Microsoft.VCRedist.2015+.x64",
                                          "--accept-source-agreements", "--accept-package-agreements"])}
        elif path == "/api/log_tail":
            try:
                with open(LOG_FILE, encoding="utf-8", errors="replace") as f:
                    lines = f.read().splitlines()[-40:]
            except OSError:
                lines = []
            home = os.path.expanduser("~")
            return {"text": "\n".join(l.replace(home, "~") for l in lines)}
        elif path == "/api/sub_install":
            if FROZEN:
                return {"ok": False, "msg": "This is the built app, so the speech engine comes with the build. Make it again with the 'Install on ...' file for your computer."}
            r = subprocess.run([sys.executable, "-m", "pip", "install", "-U", "-q", "--only-binary=:all:", "--no-input", "--disable-pip-version-check",
                                "sherpa-onnx"], capture_output=True, text=True, timeout=1200, creationflags=0x08000000 if WIN else 0)
            importlib.invalidate_caches()
            if r.returncode:
                log(f"speech engine install failed: {(r.stderr or r.stdout or '')[-800:]}")
            return {"ok": r.returncode == 0, "msg": "Speech engine installed." if r.returncode == 0 else "The install failed. Check your internet connection."}
        elif path == "/api/sub_transcribe":
            return e.add_transcribe(d.get("path"), d.get("opts", {}))
        elif path == "/api/sub_result":
            return e.task_result(self._id(d))
        elif path == "/api/sub_rechunk":
            return e.sub_rechunk(d.get("segments"), d.get("words"))
        elif path == "/api/sub_import":
            return e.sub_import(d.get("path"))
        elif path == "/api/sub_export":
            return e.sub_export(d.get("path"), d.get("segments"), d.get("formats"), d.get("style"), d.get("folder"), d.get("edit"))
        elif path in ("/api/sub_wave", "/api/sub_strip"):
            if not HEAVY.acquire(timeout=30):
                raise ValueError("GrabHawk is busy. Try again in a moment.")
            try:
                return e.sub_wave(d.get("path")) if path == "/api/sub_wave" else e.sub_strip(d.get("path"))
            finally:
                HEAVY.release()
        elif path == "/api/sub_proxy":
            r = e.sub_proxy(d.get("path"))
            if r.get("file"):
                r["stream"] = stream_key(r.pop("file"))
            return r
        elif path == "/api/sub_draft":
            return e.sub_draft(d["draft"] if isinstance(d.get("draft"), dict) else None, str(d.get("path") or ""), bool(d.get("clear")))
        elif path == "/api/sub_preview":
            if not HEAVY.acquire(blocking=False):
                raise ValueError("GrabHawk is busy. Try again in a moment.")
            try:
                return e.sub_preview(d.get("path"), d.get("segment"), d.get("style"), d.get("time"))
            finally:
                HEAVY.release()
        elif path == "/api/sub_burn":
            return e.add_burn(d.get("path"), d.get("segments"), d.get("style"), d.get("opts", {}), d.get("folder"), d.get("edit"))
        elif path == "/api/cancel":
            e.cancel(self._id(d))
        elif path == "/api/remove":
            e.remove(self._id(d))
        elif path == "/api/retry":
            e.retry(self._id(d), str(d.get("folder") or ""))
        elif path == "/api/first":
            e.first(self._id(d))
        elif path == "/api/hold":
            e.hold = bool(d.get("on"))
        elif path == "/api/start_all":
            e.start_all()
        elif path == "/api/cancel_all":
            e.cancel_all()
        elif path == "/api/clear_finished":
            e.clear_finished()
        elif path == "/api/settings":
            e.save_settings(d)
            if "theme" in d:
                window.tint(str(e.settings.get("theme") or "dark"))
        elif path == "/api/folder_info":
            return folder_info(d.get("path", ""))
        elif path == "/api/pick_folder":
            return {"path": pick_folder(sec.clean_text(d.get("initial", ""), 240))}
        elif path == "/api/open":
            return {"ok": e.open_safe(d.get("path", ""))}
        elif path == "/api/clear_history":
            e.history = []
            e.hist_n += 1
            save_json(HISTORY_FILE, [])
        elif path == "/api/space":
            return {"items": e.space_free(str(d["free"])[:40]) if d.get("free") else e.space()}
        elif path == "/api/settings_reset":
            e.reset()
        elif path == "/api/history_forget":
            return {"removed": e.forget(str(d.get("time", ""))[:40], str(d.get("file", ""))[:1000])}
        elif path == "/api/history_forget_gone":
            return {"removed": e.forget_gone()}
        elif path == "/api/history_undo":
            return {"back": e.unforget()}
        elif path == "/api/history_gone":
            return {"files": e.gone()}
        elif path == "/api/wipe":
            e.wipe()
        elif path == "/api/diagnose":
            return e.diagnose()
        elif path == "/api/install_deno":
            if WIN:
                run_in_console(["winget", "install", "-e", "--id", "DenoLand.Deno", "--accept-source-agreements", "--accept-package-agreements"])
        elif path == "/api/repair":
            if FROZEN:
                return self.ytdlp_now()
            ok = pip_install_ytdlp()
            return {"ok": ok, "msg": "Repaired. Restart GrabHawk." if ok else "The repair failed. Check your internet connection."}
        elif path == "/api/install_ffmpeg":
            if WIN:
                run_in_console(["winget", "install", "-e", "--id", "Gyan.FFmpeg", "--accept-source-agreements", "--accept-package-agreements"])
        elif path == "/api/update_ytdlp":
            if FROZEN:
                return self.ytdlp_now()
            ok = pip_install_ytdlp()
            return {"ok": ok, "msg": "yt-dlp updated. Restart the app." if ok else "Update failed."}
        else:
            raise ValueError("Unknown action")
        return {"ok": True}


# ------------------------------------------------------------------ launch
def find_browser():
    cands = []
    if WIN:
        for env in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
            base = os.environ.get(env, "")
            for rel in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe",
                        r"BraveSoftware\Brave-Browser\Application\brave.exe"):
                cands.append(os.path.join(base, rel))
    elif sys.platform == "darwin":
        cands += ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                  "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]
    else:
        cands += [shutil.which(x) or "" for x in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge")]
    return next((c for c in cands if c and os.path.isfile(c)), None)


def close_splash():
    """The Windows app shows a start-up picture the moment it is opened (packaging/GrabHawk.spec). It closes once the window is up."""
    try:
        import pyi_splash  # only exists inside the built Windows app
        pyi_splash.close()
    except Exception:  # noqa: BLE001 - running from source, or no start-up picture in this build
        return False
    return True


def work_area():
    """(x, y, width, height) of the main screen without the taskbar (Windows), or None."""
    if not WIN:
        return None
    try:
        import ctypes
        from ctypes import wintypes
        r = wintypes.RECT()
        if not ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0):  # SPI_GETWORKAREA
            return None
        return r.left, r.top, r.right - r.left, r.bottom - r.top
    except Exception as ex:  # noqa: BLE001 - not critical, the browser picks a place
        log(f"work_area: {type(ex).__name__}")
        return None


def screen_scale():
    """How much Windows enlarges things (1.25 is common on laptops). 1 when Windows already hides that from this process."""
    try:
        import ctypes
        return max(1.0, ctypes.windll.user32.GetDpiForSystem() / 96)
    except Exception:  # noqa: BLE001 - older Windows
        return 1.0


def window_box(saved, area):
    """(x, y, width, height, maximised) of the window; x is None when the system may choose. It always fits on the screen: a
    window taller than a laptop's screen used to hang over the edge. The size and place it had last time come back, unless it
    was snapped to a side or is off the screen."""
    w, h = 1280, 860
    if area:
        ax, ay, aw, ah = area
        w, h = min(w, aw - 40), min(h, ah - 24)
        x, y = ax + (aw - w) // 2, ay + (ah - h) // 2
        if saved:
            sx, sy, sw, sh, big = saved
            if big:
                return x, y, w, h, 1
            if 900 <= sw <= aw and 560 <= sh <= ah and ax - 8 <= sx and ay - 8 <= sy and sx + sw <= ax + aw + 16 and sy + sh <= ay + ah + 16:
                x, y, w, h = sx, sy, sw, sh
        return x, y, w, h, 0
    if saved and not saved[4] and saved[2] >= 900 and saved[3] >= 560:
        w, h = min(saved[2], 2400), min(saved[3], 1500)
    return None, None, w, h, 0


def window_args(saved, area):
    """The same, as Edge/Chrome options."""
    x, y, w, h, big = window_box(saved, area)
    return [f"--window-size={w},{h}"] + (["--start-maximized"] if big else []) + ([f"--window-position={x},{y}"] if x is not None else [])


def app_windows():
    """Windows only: GrabHawk's own browser windows (a visible Chrome/Edge window showing our page)."""
    if not WIN:
        return []
    if window.HWND:
        return [window.HWND]
    found = []
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def each(h, _):
            if not u.IsWindowVisible(h):
                return True
            cls = ctypes.create_unicode_buffer(64)
            u.GetClassNameW(h, cls, 64)
            if not cls.value.startswith("Chrome_WidgetWin"):
                return True
            n = u.GetWindowTextLengthW(h)
            b = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(h, b, n + 1)
            if b.value.endswith("GrabHawk") or f"127.0.0.1:{PORT}" in b.value:
                found.append(h)
            return True
        u.EnumWindows(proto(each), 0)
    except Exception:  # noqa: BLE001 - fall back to waiting for the page
        return []
    return found


def app_window_up():
    """True once the GrabHawk window is on screen (Windows)."""
    return bool(app_windows())


def splash_closer(started):
    """The start-up picture goes as soon as the app window is on screen, so the two never sit on top of each other."""
    while True:
        time.sleep(0.1)
        if SEEN_PAGE and time.time() - SEEN_PAGE > 0.25:
            why = "page"
            break
        if app_window_up() and not window.HWND:   # our own window is up before its page is: wait for the page
            why = "window"
            break
        if SEEN_UI or time.time() - started > 20:
            why = "time"
            break
    close_splash()
    if time.time() - started > 8:        # only a slow start is worth a line
        log(f"start-up picture closed after {time.time() - started:.1f}s ({why})")


def working():
    return bool(engine.active_count() or clipping.busy())


def launch_ui(url):
    """Windows: GrabHawk's own window (core/window.py), which stays here until it is closed. Everywhere else, and when that
    window cannot open, an Edge or Chrome window without tabs."""
    global LAST_PING, BYE
    if WIN and os.environ.get("GRABHAWK_WINDOW") != "browser":
        k, area = screen_scale(), work_area()
        box = window_box(engine.settings.get("win"), tuple(int(v / k) for v in area) if area else None)
        if window.open_window(url, APP_NAME, box, APP_DIR, engine.settings, working, lambda b: engine.save_settings({"win": b}),
                              lambda: bool(SEEN_PAGE), log):
            os._exit(0)
        LAST_PING, BYE = time.time(), False
    open_browser_window(url)


def open_browser_window(url):
    global WINDOW
    exe = find_browser()
    if exe:
        prof = os.path.join(APP_DIR, "profile")
        os.makedirs(prof, exist_ok=True)
        # CalculateNativeWinOcclusion makes the browser stop drawing when it believes the window is covered. When a
        # window is dragged to a side it can guess wrong and stay blank, which looks like a crash.
        args = [exe, f"--app={url}", f"--user-data-dir={prof}", "--no-first-run", "--no-default-browser-check",
                "--disable-features=CalculateNativeWinOcclusion"] + window_args(engine.settings.get("win"), work_area())
        WINDOW = subprocess.Popen(args)
    else:
        import webbrowser
        webbrowser.open(url)


def show_window():
    """GrabHawk was opened again while it is running: bring its window back instead of starting a second app."""
    if window.show():
        return
    if (app_window_up() if WIN else WINDOW is not None and WINDOW.poll() is None):
        _focus_window()
    elif BYE:
        open_browser_window(f"http://127.0.0.1:{PORT}/")


def watch():
    """Exits by itself once the window is closed and nothing is being made."""
    while True:
        time.sleep(1)
        if window.HWND:      # our own window: only closed-with-work-going-on is of interest
            if window.HIDDEN and not working():
                time.sleep(2)
                if window.HIDDEN and not working():
                    os._exit(0)
            continue
        idle = time.time() - LAST_PING
        # A minimised or sleeping window stops calling. While it is still there the app stays on, so it is alive when it comes back.
        there = not BYE and idle < 12 * 3600 and (app_window_up() if WIN else WINDOW is not None and WINDOW.poll() is None)
        if idle > (8 if BYE else 180) and not there and not working():
            os._exit(0)


def auto_update():
    s = engine.settings
    if not s.get("auto_update", True):
        return
    if FROZEN:  # no pip inside the built app: fetch the official yt-dlp package instead (used from the next start)
        try:
            ytdlp_live.fetch(YTDLP_VERSION, log)
        except Exception as ex:  # noqa: BLE001 - offline or GitHub busy: try again tomorrow
            log(f"yt-dlp check: {type(ex).__name__}: {ex}")
        return
    if time.time() - float(s.get("last_update_check", 0)) < 20 * 3600:
        return
    try:
        pip_install_ytdlp()
        s["last_update_check"] = time.time()
        save_json(SETTINGS_FILE, s)
    except Exception as ex:
        log(f"auto_update: {type(ex).__name__}: {ex}")


def main():
    global PORT
    convert_tools.BROWSER[0] = find_browser
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    PORT = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    engine.start()
    clipping.start(APP_DIR, MODEL_DIR, f"http://127.0.0.1:{PORT}", media.tool("ffmpeg"), log, pick_folder)
    threading.Thread(target=auto_update, daemon=True).start()
    threading.Thread(target=inbox_loop, daemon=True).start()
    threading.Thread(target=splash_closer, args=(time.time(),), daemon=True).start()
    if WIN:
        threading.Thread(target=winicon.keep, args=(app_windows, os.path.join(RES_DIR, "assets", "icon.ico"), log), daemon=True).start()
    threading.Thread(target=notify.watch, args=(engine, os.path.join(RES_DIR, "assets", "icon.ico")), daemon=True).start()
    threading.Thread(target=watch, daemon=True).start()
    threading.Thread(target=awake.watch, args=(working, lambda: engine.settings.get("awake", True), log), daemon=True).start()
    launch_ui(f"http://127.0.0.1:{PORT}/")
    while True:      # a browser window: the work goes on in the other threads until watch() ends the app
        time.sleep(60)


if __name__ == "__main__":
    main()
