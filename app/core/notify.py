"""Small messages from the computer itself ("Video saved") when a job ends while GrabHawk is behind other windows or minimised."""
import os
import subprocess  # nosec B404 - fixed system programs (osascript, notify-send), no shell
import sys
import threading
import time

FOCUS = {"on": False, "at": 0.0, "done": "Finished", "fail": "That did not work"}      # told by the page every few seconds
_seen: set = set()


def heard(d, clean):
    """The page says whether the person is looking at it, and the words for the messages in their language."""
    FOCUS.update(on=bool(d.get("focus")), at=time.time())
    for k in ("done", "fail"):
        if d.get(k):
            FOCUS[k] = clean(d[k], 60)


def looking():
    return FOCUS["on"] and time.time() - FOCUS["at"] < 10


def _windows(title, body, icon):
    import ctypes
    from ctypes import wintypes as w

    class Data(ctypes.Structure):
        _fields_ = [("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT), ("uFlags", w.UINT), ("uCallbackMessage", w.UINT), ("hIcon", w.HICON),
                    ("szTip", w.WCHAR * 128), ("dwState", w.DWORD), ("dwStateMask", w.DWORD), ("szInfo", w.WCHAR * 256), ("uVersion", w.UINT),
                    ("szInfoTitle", w.WCHAR * 64), ("dwInfoFlags", w.DWORD), ("guid", ctypes.c_byte * 16), ("hBalloonIcon", w.HICON)]
    u, s = ctypes.WinDLL("user32"), ctypes.WinDLL("shell32")
    u.CreateWindowExW.restype, u.LoadImageW.restype = w.HWND, w.HANDLE
    u.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
    u.LoadImageW.argtypes = [w.HINSTANCE, w.LPCWSTR, w.UINT, ctypes.c_int, ctypes.c_int, w.UINT]
    s.Shell_NotifyIconW.argtypes = [w.DWORD, ctypes.POINTER(Data)]
    h = u.CreateWindowExW(0, "STATIC", "GrabHawk message", 0, 0, 0, 0, 0, None, None, None, None)
    d = Data()
    d.cbSize, d.hWnd, d.uID, d.uFlags = ctypes.sizeof(Data), h, 7, 0x2 | 0x4 | 0x10          # icon, tip, message
    big = u.LoadImageW(None, icon, 1, 64, 64, 0x10) if icon else None
    d.hIcon = (u.LoadImageW(None, icon, 1, 16, 16, 0x10) if icon else None) or None
    d.szTip, d.szInfoTitle, d.szInfo = "GrabHawk", title[:63], (body or " ")[:255]
    d.dwInfoFlags, d.hBalloonIcon = (0x4 | 0x20 if big else 0x1), big or None                   # our own picture, large
    ok = bool(s.Shell_NotifyIconW(0, ctypes.byref(d)))

    def away():
        s.Shell_NotifyIconW(2, ctypes.byref(d))
        u.DestroyWindow(h)
    return ok, away


def show(title, body="", icon="", hold=9.0):
    """True when the computer took the message."""
    title, body = str(title)[:80], str(body)[:240]
    try:
        if os.name == "nt":
            ok, away = _windows(title, body, icon)
            time.sleep(hold)              # the message goes when its icon goes
            away()
            return ok
        if sys.platform == "darwin":
            q = [x.replace("\\", " ").replace('"', "'") for x in (body, title)]
            return subprocess.run(["osascript", "-e", f'display notification "{q[0]}" with title "{q[1]}"'], capture_output=True, timeout=10).returncode == 0  # nosec B603 B607
        return subprocess.run(["notify-send", "-a", "GrabHawk", "--", title, body], capture_output=True, timeout=10).returncode == 0  # nosec B603 B607
    except (OSError, AttributeError, ValueError, subprocess.SubprocessError):
        return False


def tell(title, body, icon=""):
    threading.Thread(target=show, args=(title, body, icon), daemon=True).start()


def watch(engine, icon=""):
    """Looks at the queue every two seconds: jobs that ended while nobody was looking become one message."""
    FOCUS["icon"] = icon
    while True:
        time.sleep(2)
        try:
            ended = [t for t in list(engine.tasks) if t.status in ("Done", "Error") and (t.id, t.status) not in _seen]
            _seen.update((t.id, t.status) for t in ended)
            ended = [t for t in ended if t.job != "analyze"]
            if not ended or looking() or not engine.settings.get("sound", True):
                continue
            bad = [t for t in ended if t.status == "Error"]
            first = (bad or ended)[0]
            name = str(first.title or "")[:90] + (f"  + {len(ended) - 1}" if len(ended) > 1 else "")
            tell(FOCUS["fail" if bad else "done"], (name + "\n" + str(first.detail or "")) if bad else name, icon)
        except Exception as e:  # noqa: BLE001 - a message is never worth stopping for
            print(f"notify: {type(e).__name__}: {e}")
