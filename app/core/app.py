"""
GrabHawk, shared part: settings, helpers and tools every feature uses.

GrabHawk - download videos, audio, thumbnails and subtitles from YouTube,
Instagram, TikTok, Facebook, X/Twitter, Reddit, Vimeo, Twitch and 1000+ more sites.

Use it for your own content, Creative Commons content, or content you have
permission to download. Respect each site's terms and copyright law.

Setup:   pip install -U yt-dlp        (optional: pip install pywebview)
FFmpeg:  winget install Gyan.FFmpeg
Run:     python app/grabhawk.py   (from the main GrabHawk folder)
"""
import hashlib  # noqa: F401 - the imports here are shared by the feature folders (from core.app import *)
import importlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import sys
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

from core import ytdlp_live  # noqa: E402 - must come before yt_dlp is imported

_YTDLP_LIVE = ""
if getattr(sys, "frozen", False):  # the built app cannot use pip: a newer yt-dlp may have been downloaded by ytdlp_live
    try:
        _YTDLP_LIVE = ytdlp_live.activate(__import__("core.update", fromlist=["build_info"]).build_info().get("ytdlp", ""))
    except Exception:  # noqa: BLE001 - never block the start over this
        _YTDLP_LIVE = ""


def _import_ytdlp():
    import yt_dlp as mod
    from yt_dlp.version import __version__ as ver
    return mod, ver


try:
    try:
        yt_dlp, YTDLP_VERSION = _import_ytdlp()
    except Exception:
        if not _YTDLP_LIVE:
            raise
        ytdlp_live.deactivate()  # the downloaded copy is broken: use the one built into the app
        yt_dlp, YTDLP_VERSION = _import_ytdlp()
except ImportError:
    msg = "yt-dlp is missing.\n\nRun this in Command Prompt:\n  pip install -U yt-dlp"
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, msg, "GrabHawk", 0x10)
    except Exception:
        print(msg)
    raise SystemExit(1)

from core import lang as langpk
from core import media
from core import security as sec
from posting import hashtags as ht

APP_NAME = "GrabHawk"
APP_VERSION = __import__("core.update", fromlist=["build_info"]).build_info()["version"]  # build time, written by packaging/stamp_build.py ("" from source)


def data_dir():
    """~/.grabhawk; a copy used before the rename keeps its ~/.omnigrab folder (videos, clips, settings stay where they are)."""
    home = os.path.expanduser("~")
    new, old = os.path.join(home, ".grabhawk"), os.path.join(home, ".omnigrab")
    return old if os.path.isdir(old) and not os.path.exists(new) else new


APP_DIR = data_dir()
SETTINGS_FILE = os.path.join(APP_DIR, "settings.json")
HISTORY_FILE = os.path.join(APP_DIR, "history.json")
QUEUE_FILE = os.path.join(APP_DIR, "queue.json")
FROZEN = getattr(sys, "frozen", False)
BASE_DIR = os.path.dirname(sys.executable) if FROZEN else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the app folder (GrabHawk/app)
RES_DIR = getattr(sys, "_MEIPASS", BASE_DIR)
WIN = sys.platform.startswith("win")

AUDIO_Q = {"320 kbps": "320", "256 kbps": "256", "192 kbps": "192",
           "128 kbps": "128", "96 kbps": "96"}
TEMPLATES = {
    "Title": "%(title).150B",
    "Uploader - Title": "%(uploader|Unknown)s - %(title).150B",
    "Date - Title": "%(upload_date|NA)s - %(title).150B",
    "Title [id]": "%(title).120B [%(id)s]",
}
PLATFORMS = [
    ("YouTube", ["youtube.com", "youtu.be"]), ("Instagram", ["instagram.com"]),
    ("TikTok", ["tiktok.com"]), ("Facebook", ["facebook.com", "fb.watch", "fb.com"]),
    ("X / Twitter", ["twitter.com", "x.com", "t.co"]), ("Reddit", ["reddit.com", "redd.it"]),
    ("Vimeo", ["vimeo.com"]), ("Twitch", ["twitch.tv"]),
    ("Dailymotion", ["dailymotion.com", "dai.ly"]), ("SoundCloud", ["soundcloud.com"]),
    ("Pinterest", ["pinterest.com", "pin.it"]), ("LinkedIn", ["linkedin.com"]),
    ("Snapchat", ["snapchat.com"]), ("Bilibili", ["bilibili.com"]),
    ("Telegram", ["t.me"]), ("Rumble", ["rumble.com"]), ("Threads", ["threads.net"]),
    ("Bluesky", ["bsky.app"]), ("Tumblr", ["tumblr.com"]), ("Odysee", ["odysee.com"]),
]

DEFAULT_OPTS = {
    "kind": "Video", "fmt": "MP4", "quality": "Best", "compat": False,
    "thumb": False, "embed_thumb": False, "subs": False, "auto_subs": True,
    "embed_subs": False, "langs": "en", "playlist": False, "max_items": 0,
    "metadata": True, "desc": False, "clip_start": "", "clip_end": "",
    "clip_label": "", "clip_tag": "", "vertical": "", "precise": True,
    "clip_tags": [], "clip_caption": "", "cap_on": False, "cap_style": {}, "clip_words": [], "title_on": False,
    "tight": False, "emoji_on": False, "logo_on": False,
}
CLIP_ONLY = ("clip_label", "clip_tag", "clip_tags", "clip_caption", "vertical", "precise", "cap_on", "cap_style", "clip_words", "title_on", "tight", "emoji_on", "logo_on")
VERTICAL = ("crop", "blur", "face", "split", "game")
SMART = ("face", "split", "game")
DEFAULT_SETTINGS = {
    "folder": os.path.join(os.path.expanduser("~"), "Downloads"),
    "template": "Title", "limit_mb": 0, "parallel": 2, "fragments": 4,
    "cookies": "None", "proxy": "", "auto_open": False, "sound": True, "awake": True,
    "theme": "dark", "accent": "ember", "fx": "full", "auto_update": True, "app_updates": True,
    "last_update_check": 0, "onboarded": False, "ask_location": True, "save_history": True,
    "allow_node": False, "remote_solver": False,
    "lang": "", "ui_mode": "easy", "speak": False, "rail_min": False, "win": [], "clip_watch": True, "tours": [], "tours_off": False, "cap_looks": [], "conv_last": {},
    "brand": {"logo": "", "logo_pos": "tr", "logo_size": 16, "style": {}},
    "recent_folders": [], "opts": dict(DEFAULT_OPTS),
}
BROWSERS = ["None", "chrome", "edge", "firefox", "brave", "opera"]
ALLOWED_FMT = {"Video": ("MP4", "MKV", "WEBM"), "Audio": ("MP3", "M4A", "WAV", "OPUS", "FLAC"),
               "Thumbnail": ("JPG", "PNG", "WEBP"), "Subtitles": ("SRT", "VTT", "ASS")}
KIND_DEFAULT = {"Video": ("MP4", "Best"), "Audio": ("MP3", "320 kbps"), "Thumbnail": ("JPG", ""), "Subtitles": ("SRT", "")}
EXTRA_FORBIDDEN = (BASE_DIR, APP_DIR)
MAX_URLS, MAX_TASKS, MAX_BODY = 100, 500, 4_000_000
MODEL_DIR = os.path.join(APP_DIR, "models")
OG_THUMB = re.compile(r"^og:[0-9a-f]{24}$")
THUMB_DIR = os.path.join(APP_DIR, "thumbs")      # still frames of local files, shown in the queue and history
LANG_MAKE_LOCK = threading.Lock()
BRAND_DIR = os.path.join(APP_DIR, "brand")       # the user's logo
LANG_DIRS = (os.path.join(RES_DIR, "core", "lang_packs"), os.path.join(APP_DIR, "lang"))   # built-in packs, then packs made with the AI helper
media.BASE_DIR = BASE_DIR
PROXY_RE = re.compile(r"^(https?|socks4a?|socks5h?)://[A-Za-z0-9._~:/?#@!$&'()*+,;=%\[\]-]{1,200}$")
CLIP_TAG_RE = re.compile(r"^\d{2,3} \[[0-9hms]+ to [0-9hms]+\]$")
LANGS_RE = re.compile(r"^[A-Za-z0-9_.*, -]{1,60}$")
HEAVY = threading.BoundedSemaphore(4)  # at most 4 slow lookups (info, hashtags) at the same time
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
BUSY = ("Starting", "Downloading", "Processing")


# ------------------------------------------------------------------ helpers
def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


_SAVING = threading.Lock()


def save_json(path, data):
    """The new file is written beside the old one and takes its place only when it is complete, so a power cut never leaves half a file."""
    tmp = path + ".tmp"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        text = json.dumps(data, indent=2, ensure_ascii=False)
        with _SAVING:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            for n in range(5):
                try:
                    os.replace(tmp, path)
                    break
                except PermissionError:      # Windows: a virus scanner is looking at the file just now
                    if n == 4:
                        raise
                    time.sleep(0.05 * (n + 1))
    except Exception as ex:
        log(f"save_json: {type(ex).__name__}: {ex}")


def platform_of(url):
    host = urllib.parse.urlparse(url).netloc.lower()
    for name, doms in PLATFORMS:
        if any(host == d or host.endswith("." + d) for d in doms):
            return name
    parts = host.replace("www.", "").split(".")
    return (parts[-2] if len(parts) >= 2 else host or "Web").capitalize()


def hms(sec):
    sec = int(round(float(sec)))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}h{m:02d}m{s:02d}s" if h else f"{m:02d}m{s:02d}s"


def parse_time(txt):
    txt = str(txt or "").strip()
    if not txt:
        return None
    try:
        secs = 0.0
        for p in txt.split(":"):
            secs = secs * 60 + float(p)
        return secs
    except ValueError:
        return None


LOG_FILE = os.path.join(APP_DIR, "grabhawk.log")


def log(msg):
    """Short problem log in ~/.grabhawk/grabhawk.log (kept under 200 KB), so real causes can be checked later."""
    try:
        os.makedirs(APP_DIR, exist_ok=True)
        if os.path.isfile(LOG_FILE) and os.path.getsize(LOG_FILE) > 200_000:
            os.replace(LOG_FILE, LOG_FILE + ".old")
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + sec.clean_text(str(msg), 800) + "\n")
    except OSError:
        return  # the log is only a helper; a full or read-only disk must not break the app


def short_err(msg, n=220):
    """A short, path-free error text that is safe to show and copy."""
    msg = str(msg).replace(os.path.expanduser("~"), "~")
    msg = re.sub(r"SPEECH_(MODEL|LOAD|LISTEN)_FAILED:(\w+:)?\s*", "", msg)
    return sec.clean_text(msg, n)


SPEECH_FIX = {"deep": "", "offline": "model", "blocked": "model", "broken": "modelfresh", "engine": "speech", "runtime": "vcredist", "disk": ""}

SPEECH_MSG = {
    "runtime": "A Windows part that the speech engine needs is missing or broken (Microsoft Visual C++ runtime). Press Install Windows runtime, then try again.",
    "offline": "The speech model could not be downloaded because this computer seems to be offline. Connect to the internet and press Try again. It is needed only once.",
    "blocked": "The speech model download was blocked or timed out (a firewall, VPN, proxy or a slow network). Press Try again; the app also tries a mirror. It resumes where it stopped.",
    "disk": "There is not enough free space to save the speech model (about 1 GB needed while it unpacks). Free some space and press Try again.",
    "deep": "GrabHawk is in a folder too deep for Windows to load the speech engine. Move the GrabHawk folder somewhere short, like C:\\GrabHawk, and start it again.",
    "engine": "The speech engine is not installed properly. On the Subtitles page press Install speech engine, then try again.",
    "broken": "The speech model could not be loaded. Press Download a fresh copy, then try again. If it keeps happening, press Copy details and send them.",
}


def friendly_error(err):
    """Returns (message, fix). fix is one of '', 'js', 'cookies', 'update', 'ffmpeg', 'folder' and a few more (FIX in ui.html)."""
    msg = ANSI_RE.sub("", str(err)).replace("ERROR:", "").strip()
    low = msg.lower()
    if "speech_model_failed" in low or "huggingface" in low or "hf_hub" in low or "localentrynotfound" in low:
        kind = low.split("speech_model_failed:", 1)[1].split(":", 1)[0] if "speech_model_failed:" in low else "offline"
        return SPEECH_MSG.get(kind, SPEECH_MSG["broken"]), SPEECH_FIX.get(kind, "modelfresh")
    if "speech_deep_folder" in low:
        return SPEECH_MSG["deep"], ""
    if "speech_engine_missing" in low:
        return "The speech engine is not installed yet. Open Subtitles and press Auto-subtitle; it installs itself.", "speech"
    if "libass" in low or ("no such filter" in low and "ass" in low):
        return "Your FFmpeg build cannot draw captions. Reinstall FFmpeg with: winget install Gyan.FFmpeg", "ffmpeg"
    if "invalid data found" in low or "moov atom not found" in low or "could not read this file" in low:
        return "This file looks damaged or is not a media file.", ""
    if "unknown encoder" in low or ("encoder" in low and "not found" in low):
        return "Your FFmpeg build does not include the encoder this format needs. Reinstall FFmpeg with: winget install Gyan.FFmpeg", "ffmpeg"
    if "no space left" in low or "errno 28" in low or "not enough space" in low or "not enough free disk" in low:
        return "The drive is full. Free some space, or choose another folder.", "folder"
    if re.search(r"winerror (3|15|21|53|55|67|267|1167)\b|errno (6|19|20|30|107|116)\b", low) or "read-only file system" in low:
        return "The save folder cannot be reached. Connect the drive or USB stick again, or choose another folder.", "folder"
    if "errno 27" in low or "file too large" in low or "winerror 223" in low:
        return "This drive cannot hold files over 4 GB (FAT32, common on USB sticks). Choose a folder on another drive, or a smaller quality.", "folder"
    if "name too long" in low or "errno 36" in low or "winerror 206" in low:
        return "The file name with its folder is too long for this computer. Choose a folder with a shorter path.", "folder"
    if "permission denied" in low or "errno 13" in low or "winerror 5" in low or "winerror 32" in low:
        return "The computer did not let GrabHawk write that file. Close the file if it is open somewhere, or choose another folder.", "folder"
    if "premieres in" in low or "will begin in" in low or "live event will" in low or "not started" in low:
        return "This live video or premiere has not started yet. Try again once it is running.", ""
    if "drm" in low:
        return "This video is copy protected (DRM), so it cannot be saved. Netflix, Prime Video and Spotify work this way.", ""
    if "not available in your country" in low or "geo" in low and ("restrict" in low or "block" in low) or "not made this video available in your" in low:
        return "This video is blocked in your country by whoever posted it. Nothing is wrong with GrabHawk.", ""
    if "no video could be found" in low or "there is no video" in low or "no video in this post" in low or "does not have any video" in low or "no media found" in low:
        return "There is no video at this link, only a picture or text. Open the post, start the video and copy its own link.", ""
    if "http error 404" in low or "http error 410" in low:
        return "Nothing is at this link any more. It may be deleted, or the link was not copied completely.", ""
    if re.search(r"http error 5\d\d", low):
        return "The site itself has a problem right now. Try again in a few minutes.", ""
    if any(k in low for k in ("javascript runtime", "js runtime", "challenge solving failed", "signature solving failed",
                              "n challenge", "only images are available", "yt-dlp-ejs")):
        return ("YouTube needs a small helper (Deno) to open this video. Go to Settings > Check my setup and press "
                "Fix, then retry."), "js"
    if ("ffmpeg" in low or "ffprobe" in low) and any(k in low for k in ("is missing", "not found", "not installed", "no such file", "cannot find", "is not recognized")):
        return "FFmpeg is missing. Install it once, then restart the app.", "ffmpeg"
    if "no such filter" in low and "ass" in low or "libass" in low:
        return "Your FFmpeg cannot draw captions (libass is missing). Press Install FFmpeg, then restart the app.", "ffmpeg"
    if "ffmpeg exited with code" in low or "invalid data found" in low:
        return "The video could not be read or cut. Press Try again; if it keeps happening, the site may not allow cutting this video.", ""
    if "429" in low or "too many requests" in low or "rate-limit" in low or "rate limit" in low:
        return ("The site is limiting requests from your connection. Wait a few minutes and retry. "
                "Choosing your browser under Settings > Browser cookies can also help."), "cookies"
    if any(k in low for k in ("login", "sign in", "not a bot", "cookies", "private", "members-only", "age-restricted", "confirm your age")):
        return ("This site asks for a login. Choose the browser you are signed in with under "
                "Settings > Browser cookies, then retry."), "cookies"
    if "requested format is not available" in low:
        return ("This video does not offer the chosen quality, or YouTube blocked some formats. Try another quality. "
                "If it keeps happening, open Settings > Check my setup."), "js"
    if "unsupported url" in low:
        return "This link isn't supported or doesn't contain a video.", ""
    if any(k in low for k in ("proxy", "tunnel connection", "name or service not known", "getaddrinfo", "network is unreachable", "connection refused")):
        return "Could not reach the site. Check your internet connection (and the VPN or proxy, if you use one), then try again.", ""
    if "403" in low or "unable to extract" in low or "nsig" in low:
        return "The site changed something. Updating the downloader usually fixes this.", "update"
    if "unavailable" in low or "removed" in low or "deleted" in low or "not available in your country" in low:
        return "This video is unavailable. It may be deleted, private or blocked in your region.", ""
    if "name or service not known" in low or "getaddrinfo" in low or "timed out" in low or "connection" in low:
        return "Could not reach the site. Check your internet connection and try again.", ""
    return msg[:240], ""


def find_js_runtime(name):
    """Locate a JavaScript runtime, including places winget installs it that the running app's PATH may not know yet."""
    found = shutil.which(name)
    if found:
        return found
    if WIN:
        home, local = os.path.expanduser("~"), os.environ.get("LOCALAPPDATA", "")
        guesses = {
            "deno": [os.path.join(home, ".deno", "bin", "deno.exe"), os.path.join(local, "Microsoft", "WinGet", "Links", "deno.exe")],
            "node": [r"C:\Program Files\nodejs\node.exe"],
            "bun": [os.path.join(home, ".bun", "bin", "bun.exe")],
        }.get(name, [])
        import glob
        if name == "deno":
            guesses += glob.glob(os.path.join(local, "Microsoft", "WinGet", "Packages", "DenoLand.Deno_*", "deno.exe"))
        for g in guesses:
            if os.path.isfile(g):
                return g
    return ""


def pip_install_ytdlp():
    """Install or repair yt-dlp together with the pieces YouTube needs (yt-dlp-ejs) and browser impersonation."""
    base = [sys.executable, "-m", "pip", "install", "-U", "-q", "--only-binary=:all:", "--no-input", "--disable-pip-version-check"]
    for spec in ("yt-dlp[default,curl-cffi]", "yt-dlp[default]"):
        r = subprocess.run(base + [spec], capture_output=True, text=True, timeout=600,
                           creationflags=0x08000000 if WIN else 0)
        if r.returncode == 0:
            return True
    return False


def setup_ffmpeg():
    for name in ("ffmpeg.exe", "ffmpeg"):
        if os.path.isfile(os.path.join(BASE_DIR, name)):
            os.environ["PATH"] = BASE_DIR + os.pathsep + os.environ.get("PATH", "")
            break
    return shutil.which("ffmpeg") is not None


def open_path(path):
    if not path or not os.path.exists(path):
        return False
    try:
        if WIN:
            os.startfile(path)
        elif sys.platform == "darwin":
            subprocess.Popen([sys_exe("open"), path])
        else:
            subprocess.Popen([sys_exe("xdg-open"), path])
        return True
    except Exception:
        return False


def sys_exe(name):
    """Full path of a system program, so a file with the same name in the current folder is never run."""
    if WIN and name == "powershell":
        p = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
        if os.path.isfile(p):
            return p
    return shutil.which(name) or name


def run_in_console(args):
    """Runs a fixed installer command in its own console window (no shell string, nothing from the user)."""
    exe = shutil.which(args[0])
    if not exe:
        return False
    subprocess.Popen([os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "cmd.exe"), "/k", exe] + args[1:],
                     creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
    return True


def pick_folder(initial):
    try:
        if WIN:
            ps = ("Add-Type -AssemblyName System.Windows.Forms;"
                  "$o=New-Object System.Windows.Forms.Form;$o.TopMost=$true;$o.ShowInTaskbar=$false;"
                  "$o.Opacity=0;$o.StartPosition='CenterScreen';$o.Width=1;$o.Height=1;$o.Show();"
                  "$f=New-Object System.Windows.Forms.FolderBrowserDialog;"
                  "$f.Description='Choose where to save your download';$f.ShowNewFolderButton=$true;"
                  "try{$f.UseDescriptionForTitle=$true}catch{};$f.SelectedPath=$env:OG_INITIAL;"
                  "if($f.ShowDialog($o) -eq 'OK'){Write-Output $f.SelectedPath};$o.Close()")
            env = {**os.environ, "OG_INITIAL": sec.clean_text(initial, 1000)}
            r = subprocess.run([sys_exe("powershell"), "-NoProfile", "-STA", "-Command", ps],
                               capture_output=True, text=True, creationflags=0x08000000, env=env)
            return r.stdout.strip()
        if sys.platform == "darwin":
            r = subprocess.run([sys_exe("osascript"), "-e", 'POSIX path of (choose folder)'],
                               capture_output=True, text=True)
            return r.stdout.strip()
        if shutil.which("zenity"):
            r = subprocess.run([sys_exe("zenity"), "--file-selection", "--directory"],
                               capture_output=True, text=True)
            return r.stdout.strip()
    except Exception as ex:
        log(f"pick_folder: {type(ex).__name__}: {ex}")
    return ""


def clean_looks(v):
    """The caption looks a person saved: [{"n": name, "s": style}], at most 12."""
    out = []
    for x in (v if isinstance(v, list) else [])[:12]:
        if isinstance(x, dict) and isinstance(x.get("s"), dict):
            name = media.clean_caption_text(x.get("n"))[:30]
            st = {k: q for k, q in media.clean_style(x["s"]).items() if k not in ("pos", "at", "kw")}
            if name:
                out.append({"n": name, "s": st})
    return out


def pick_files(kind, multi):
    if kind == "any":   # the Convert page: everything GrabHawk can convert
        from convert import formats as _fm
        exts = ";".join("*" + e for e in sorted(_fm.ALL_EXT))
    else:
        exts = "*.png;*.jpg;*.jpeg;*.webp" if kind == "image" else "*.srt;*.vtt" if kind == "subs" else ";".join("*" + e for e in sorted(media.VIDEO_EXT if kind == "video" else media.MEDIA_EXT))
    try:
        if WIN:
            ps = ("Add-Type -AssemblyName System.Windows.Forms;"
                  "$o=New-Object System.Windows.Forms.Form;$o.TopMost=$true;$o.ShowInTaskbar=$false;$o.Opacity=0;"
                  "$o.StartPosition='CenterScreen';$o.Width=1;$o.Height=1;$o.Show();"
                  "$f=New-Object System.Windows.Forms.OpenFileDialog;$f.Multiselect=$%s;$f.Title='Choose a file';"
                  "$f.Filter='Supported files|%s|All files|*.*';"
                  "if($f.ShowDialog($o) -eq 'OK'){$f.FileNames|ForEach-Object{Write-Output $_}};$o.Close()" % ("true" if multi else "false", exts))
            r = subprocess.run([sys_exe("powershell"), "-NoProfile", "-STA", "-Command", ps], capture_output=True, text=True, creationflags=0x08000000)
        elif sys.platform == "darwin":
            r = subprocess.run([sys_exe("osascript"), "-e", "POSIX path of (choose file)"], capture_output=True, text=True)
        elif shutil.which("zenity"):
            r = subprocess.run([sys_exe("zenity"), "--file-selection"] + (["--multiple", "--separator=\n"] if multi else []), capture_output=True, text=True)
        else:
            return []
        return [x.strip() for x in r.stdout.splitlines() if x.strip()][:50]
    except Exception:
        return []


_LIBASS = []


def libass_ok():
    if not _LIBASS:
        ff = media.tool("ffmpeg")
        try:
            out = subprocess.run([ff, "-hide_banner", "-filters"], capture_output=True, text=True, timeout=20, creationflags=0x08000000 if WIN else 0).stdout if ff else ""
        except Exception:
            out = ""
        _LIBASS.append(bool(re.search(r"\bass\b", out)))
    return _LIBASS[0]


def places():
    home = os.path.expanduser("~")
    roots = [r for r in (os.environ.get("OneDrive"), home) if r]
    out = []
    for label, names in (("Downloads", ["Downloads"]), ("Videos", ["Videos", "Movies"]),
                         ("Music", ["Music"]), ("Desktop", ["Desktop"]),
                         ("Documents", ["Documents"]), ("Pictures", ["Pictures"])):
        for path in (os.path.join(r, n) for r in roots for n in names):
            if os.path.isdir(path):
                out.append({"name": label, "path": path})
                break
    return out


def folder_info(path):
    try:
        p = sec.clean_folder(path, EXTRA_FORBIDDEN)
    except sec.ValidationError as e:
        return {"path": str(path or ""), "exists": False, "free": 0, "writable": False, "error": str(e)}
    probe = p
    while not os.path.isdir(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    try:
        free = shutil.disk_usage(probe).free
    except Exception:
        free = 0
    return {"path": p, "exists": os.path.isdir(p), "free": free, "writable": os.access(probe, os.W_OK)}


def clean_opts(o, default_folder, allow_clip=False):
    """Whitelist and coerce every option that comes from the UI (or from a saved file)."""
    o = o if isinstance(o, dict) else {}
    d = dict(DEFAULT_OPTS)
    d["kind"] = o.get("kind") if o.get("kind") in ALLOWED_FMT else "Video"
    fmt = str(o.get("fmt", "")).upper()
    d["fmt"] = fmt if fmt in ALLOWED_FMT[d["kind"]] else KIND_DEFAULT[d["kind"]][0]
    q = str(o.get("quality", ""))
    ok = q == "Best" or re.fullmatch(r"\d{3,4}p", q) or re.fullmatch(r"\d{2,3} kbps", q) \
        or (q == "" and d["kind"] in ("Thumbnail", "Subtitles"))
    d["quality"] = q if ok else KIND_DEFAULT[d["kind"]][1]
    for k in ("compat", "thumb", "embed_thumb", "subs", "auto_subs", "embed_subs", "playlist", "metadata", "desc"):
        d[k] = bool(o.get(k, DEFAULT_OPTS[k]))
    langs = str(o.get("langs", "en")).strip()
    d["langs"] = langs if LANGS_RE.match(langs) else "en"
    try:
        d["max_items"] = max(0, min(1000, int(o.get("max_items") or 0)))
    except (TypeError, ValueError):
        d["max_items"] = 0
    cs, ce = parse_time(o.get("clip_start")), parse_time(o.get("clip_end"))
    cs_ok = cs is not None and 0 <= cs <= 1e6
    d["clip_start"] = str(cs) if cs_ok else ""
    d["clip_end"] = str(ce) if (ce is not None and ce <= 1e6 and ce > (cs if cs_ok else 0)) else ""
    d["vertical"] = o.get("vertical") if o.get("vertical") in VERTICAL else ""
    d["precise"] = bool(o.get("precise", True))
    if allow_clip:
        d["clip_label"] = sec.clean_text(o.get("clip_label"), 90)
        d["clip_tag"] = o.get("clip_tag") if CLIP_TAG_RE.match(str(o.get("clip_tag", ""))) else ""
        d["clip_tags"] = sec.clean_hashtags(o.get("clip_tags"))
        d["clip_caption"] = sec.clean_text(o.get("clip_caption"), 200)
        d["clip_words"] = media.clean_words(o.get("clip_words"), 3000)
        d["cap_on"] = bool(o.get("cap_on")) and bool(d["clip_words"])
        d["cap_style"] = media.clean_style(o.get("cap_style")) if d["cap_on"] else {}
        d["title_on"] = bool(o.get("title_on"))
        d["tight"] = bool(o.get("tight"))  # both need the words of the clip; render() skips them when there are none
        d["emoji_on"] = bool(o.get("emoji_on"))
        d["logo_on"] = bool(o.get("logo_on"))
    d["folder"] = sec.clean_folder(o.get("folder") or default_folder, EXTRA_FORBIDDEN)
    return d


def clean_brand(b, keep_logo=True):
    b = b if isinstance(b, dict) else {}
    logo = b.get("logo") if keep_logo else ""
    logo = logo if isinstance(logo, str) and os.path.dirname(os.path.abspath(logo or "x")) == os.path.abspath(BRAND_DIR) and os.path.isfile(logo) else ""
    try:
        size = max(6, min(40, int(b.get("logo_size", 16))))
    except (TypeError, ValueError):
        size = 16
    return {"logo": logo, "logo_pos": b.get("logo_pos") if b.get("logo_pos") in ("tl", "tr", "bl", "br") else "tr", "logo_size": size,
            "style": media.clean_style(b.get("style")) if b.get("style") else {}}


def public_settings(s):
    """Settings as the page sees them. The old AI helper key (now in Clips > Clip settings) is never sent back."""
    out = dict(s)
    out.pop("ai", None)
    return out


TOUR_PAGES = ("home", "download", "convert", "subtitles", "queue", "history", "settings", "clips")


def clean_conv(v):
    """The type last chosen on the Convert page for each kind of file, and where it was saved: {"video": "MP3", "save": "same"}."""
    v = v if isinstance(v, dict) else {}
    out = {k: v[k] for k in ("video", "audio", "image", "pdf", "doc", "subs", "archive") if isinstance(v.get(k), str) and re.fullmatch(r"[A-Z0-9]{2,5}", v[k])}
    if v.get("save") in ("same", "default"):
        out["save"] = v["save"]
    return out


def clean_tours(v):
    """Which sections already showed their tour: a short list of known page names."""
    return sorted({x for x in v if x in TOUR_PAGES}) if isinstance(v, list) else []


def clean_win(v):
    """Where the window was: [x, y, width, height, maximised], or [] when it does not make sense."""
    if not isinstance(v, list) or len(v) != 5 or not all(isinstance(n, (int, float)) and not isinstance(n, bool) and abs(n) < 20000 for n in v):
        return []
    x, y, w, h, big = (int(n) for n in v)
    return [x, y, w, h, 1 if big else 0] if w >= 300 and h >= 300 else []


def clean_settings(raw):
    """Validate settings.json on load so a damaged or tampered file can never break or abuse the app."""
    raw = raw if isinstance(raw, dict) else {}
    s = {k: (list(v) if isinstance(v, list) else dict(v) if isinstance(v, dict) else v) for k, v in DEFAULT_SETTINGS.items()}

    def pick(key, allowed):
        s[key] = raw[key] if raw.get(key) in allowed else DEFAULT_SETTINGS[key]
    pick("template", TEMPLATES)
    pick("cookies", BROWSERS)
    pick("theme", ("dark", "light", "system"))
    pick("accent", ("ember", "cobalt", "emerald", "rose"))
    pick("ui_mode", ("easy", "pro"))
    s["lang"] = raw.get("lang") if raw.get("lang") in langpk.BUILTIN or raw.get("lang") in langpk.packs(LANG_DIRS) else ""
    s["fx"] = "reduced" if raw.get("fx") in ("reduced", "low", "off") else "full"
    for k in ("auto_open", "sound", "awake", "auto_update", "app_updates", "onboarded", "ask_location", "save_history", "allow_node", "remote_solver", "speak", "rail_min", "clip_watch", "tours_off"):
        s[k] = bool(raw.get(k, DEFAULT_SETTINGS[k]))
    s["tours"] = clean_tours(raw.get("tours"))
    s["conv_last"] = clean_conv(raw.get("conv_last"))
    s["cap_looks"] = clean_looks(raw.get("cap_looks"))
    s["win"] = clean_win(raw.get("win"))
    for k, lo, hi in (("parallel", 1, 4), ("fragments", 1, 8)):
        try:
            s[k] = max(lo, min(hi, int(raw.get(k, DEFAULT_SETTINGS[k]))))
        except (TypeError, ValueError):
            pass
    try:
        s["limit_mb"] = max(0.0, min(1000.0, float(raw.get("limit_mb", 0))))
    except (TypeError, ValueError):
        s["limit_mb"] = 0
    try:
        s["last_update_check"] = float(raw.get("last_update_check", 0))
    except (TypeError, ValueError):
        s["last_update_check"] = 0
    px = str(raw.get("proxy", "")).strip()
    s["proxy"] = px if PROXY_RE.match(px) else ""
    try:
        s["folder"] = sec.clean_folder(raw.get("folder") or DEFAULT_SETTINGS["folder"], EXTRA_FORBIDDEN)
    except sec.ValidationError:
        s["folder"] = DEFAULT_SETTINGS["folder"]
    rf = []
    for f in (raw.get("recent_folders") if isinstance(raw.get("recent_folders"), list) else []):
        try:
            rf.append(sec.clean_folder(f, EXTRA_FORBIDDEN))
        except sec.ValidationError:
            pass
    s["recent_folders"] = rf[:6]
    s["brand"] = clean_brand(raw.get("brand"))
    try:
        op = clean_opts(raw.get("opts"), s["folder"])
    except sec.ValidationError:
        op = dict(DEFAULT_OPTS)
    op.pop("folder", None)
    for k in CLIP_ONLY:
        op[k] = DEFAULT_OPTS[k]
    s["opts"] = op
    return s


def post_info(o):
    """Title, caption and hashtags of a clip, for the Post kit. None for anything that is not a video clip."""
    if not o.get("clip_start") or o.get("kind") != "Video":
        return None
    return {"title": o.get("clip_label", ""), "caption": o.get("clip_caption", ""), "tags": list(o.get("clip_tags") or [])[:30],
            "vertical": o.get("vertical") in VERTICAL}


_CancelBase = getattr(yt_dlp.utils, "DownloadCancelled", Exception)


class UserCancel(_CancelBase):
    pass


class QuietLogger:
    def debug(self, m): pass
    def info(self, m): pass
    def warning(self, m): pass
    def error(self, m): pass


def qheight(q):
    m = re.match(r"(\d{3,4})p", str(q))
    return int(m.group(1)) if m else None


def sort_for(fmt, height, compat):
    """yt-dlp 'res' is the smaller side, so portrait videos (TikTok/Reels) are capped correctly."""
    out = ["res:%d" % height] if height else []
    if fmt == "MP4" and compat:
        out += ["vcodec:h264", "acodec:aac"]
    elif fmt == "WEBM":
        out += ["vcodec:vp9", "acodec:opus"]
    return out
