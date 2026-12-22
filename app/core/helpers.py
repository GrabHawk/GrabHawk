"""Small helpers for the window: noticing a copied link, and the "Report a problem" text.

clipboard_link(): the text on the clipboard, but only when it is one web link (http or https, under 2,000 characters).
Anything else (passwords, notes, numbers) is never returned or stored; it is read and dropped right here.

problem_report(): a plain text the person can read before sending: the GrabHawk and Windows versions, which tools are
present, the main settings and the last lines of the log. Home folder paths become ~, and anything that looks like a key,
token, cookie or password is replaced with [hidden].
"""
import os
import platform
import re
import shutil
import subprocess  # nosec B404 - only the fixed clipboard tools on macOS and Linux
import sys
import urllib.parse

WIN = sys.platform.startswith("win")
URL_RE = re.compile(r"^https?://[^\s<>\"']{3,1990}$", re.I)
SECRET_RE = re.compile(r"(?i)((?:api[_-]?key|token|secret|password|passwd|cookie|authorization|bearer|sessionid|sapisid)[\"'\s:=]+)[^\s\"',;]+")
LONG_RE = re.compile(r"\b[A-Za-z0-9_\-]{32,}\b")
QUERY_SECRET_RE = re.compile(r"(?i)([?&](?:key|token|sig|signature|auth|access_token)=)[^&\s]+")


def _win_clipboard():
    import ctypes
    from ctypes import wintypes
    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    u.OpenClipboard.argtypes, u.OpenClipboard.restype = [wintypes.HWND], wintypes.BOOL
    u.GetClipboardData.argtypes, u.GetClipboardData.restype = [wintypes.UINT], wintypes.HANDLE
    u.IsClipboardFormatAvailable.argtypes, u.IsClipboardFormatAvailable.restype = [wintypes.UINT], wintypes.BOOL
    k.GlobalLock.argtypes, k.GlobalLock.restype = [wintypes.HGLOBAL], wintypes.LPVOID
    k.GlobalUnlock.argtypes, k.GlobalUnlock.restype = [wintypes.HGLOBAL], wintypes.BOOL
    k.GlobalSize.argtypes, k.GlobalSize.restype = [wintypes.HGLOBAL], ctypes.c_size_t
    if not u.IsClipboardFormatAvailable(13) or not u.OpenClipboard(None):  # 13 = CF_UNICODETEXT
        return ""
    try:
        h = u.GetClipboardData(13)
        if not h or k.GlobalSize(h) > 8192:  # a link is short; a long text is not one
            return ""
        p = k.GlobalLock(h)
        if not p:
            return ""
        try:
            return ctypes.wstring_at(p)
        finally:
            k.GlobalUnlock(h)
    finally:
        u.CloseClipboard()


def _run(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=1.5)  # nosec B603 - fixed command, no shell
        return r.stdout[:8192].decode("utf-8", "replace") if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def clipboard_text():
    if WIN:
        try:
            return _win_clipboard()
        except Exception:  # noqa: BLE001 - another app may hold the clipboard; try again next time
            return ""
    if sys.platform == "darwin":
        return _run(["pbpaste"]) if shutil.which("pbpaste") else ""
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-paste"):
        return _run(["wl-paste", "--no-newline", "--type", "text/plain"])
    if shutil.which("xclip"):
        return _run(["xclip", "-selection", "clipboard", "-o"])
    if shutil.which("xsel"):
        return _run(["xsel", "-ob"])
    return ""


def clipboard_link():
    t = (clipboard_text() or "").strip()
    if not URL_RE.match(t):
        return ""
    host = (urllib.parse.urlsplit(t).hostname or "").lower()
    if not host or host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local"):
        return ""
    return t


def hide_secrets(text, home=None):
    home = home or os.path.expanduser("~")
    text = text.replace(home, "~")
    text = SECRET_RE.sub(lambda m: m.group(1) + "[hidden]", text)
    text = QUERY_SECRET_RE.sub(lambda m: m.group(1) + "[hidden]", text)
    return LONG_RE.sub("[hidden]", text)


def problem_report(app_version, ytdlp_version, log_file, settings, tools, note=""):
    try:
        with open(log_file, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()[-80:]
    except OSError:
        lines = []
    keep = ("language", "theme", "fx", "easy", "quality", "kind", "cookies_browser", "auto_update", "app_updates", "rail_min", "win")
    sets = ", ".join(f"{k}={settings.get(k)}" for k in keep if k in settings)
    parts = [
        "What happened (please write it here):",
        note.strip() or "",
        "",
        "---- about this computer (made by GrabHawk, nothing secret) ----",
        f"GrabHawk: {app_version or 'from source'}",
        f"System: {platform.platform()} ({platform.machine()})",
        f"Python: {platform.python_version()}{' (built app)' if getattr(sys, 'frozen', False) else ''}",
        f"yt-dlp: {ytdlp_version}",
        "Tools: " + ", ".join(f"{k} {'yes' if v else 'no'}" for k, v in tools.items()),
        f"Settings: {sets}",
        "",
        "---- last lines of the log ----",
        *lines,
    ]
    return hide_secrets("\n".join(parts))
