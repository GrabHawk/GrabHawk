"""Windows only: gives GrabHawk's browser window GrabHawk's own icon.

The window belongs to Edge or Chrome, so the taskbar and Alt+Tab show the browser's idea of an icon, often a plain globe.
This sets the window's icon, and the taskbar identity (name, icon, what a pinned button starts), so it looks and pins like
any other app."""
import ctypes
import os
import sys
import time

APP_ID = "GrabHawk.App"     # the same id is on the Start menu shortcut (packaging/GrabHawk.iss), so both share one button
WM_GETICON, WM_SETICON = 0x7F, 0x80


class _GUID(ctypes.Structure):
    _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort), ("d", ctypes.c_ubyte * 8)]

    @classmethod
    def of(cls, a, b, c, *d):
        return cls(a, b, c, (ctypes.c_ubyte * 8)(*d))


class _KEY(ctypes.Structure):
    _fields_ = [("fmt", _GUID), ("pid", ctypes.c_ulong)]


class _VAR(ctypes.Structure):   # PROPVARIANT holding a text
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort),
                ("text", ctypes.c_wchar_p), ("pad", ctypes.c_void_p)]


def _identity(hwnd, props):
    """props: [(number, text)] of System.AppUserModel.*: 2 what a pinned button starts, 3 icon, 4 name, 5 id."""
    ole, shell = ctypes.windll.ole32, ctypes.windll.shell32
    ole.CoInitializeEx(None, 2)
    iid = _GUID.of(0x886D8EEB, 0x8CF2, 0x4446, 0x8D, 0x02, 0xCD, 0xBA, 0x1D, 0xBD, 0xCF, 0x99)
    fmt = _GUID.of(0x9F4C2855, 0x9F79, 0x4B39, 0xA8, 0xD0, 0xE1, 0xD4, 0x2D, 0xE1, 0xD5, 0xF3)
    store = ctypes.c_void_p()
    shell.SHGetPropertyStoreForWindow.argtypes = [ctypes.c_void_p, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)]
    if shell.SHGetPropertyStoreForWindow(hwnd, ctypes.byref(iid), ctypes.byref(store)) != 0 or not store:
        return False
    table = ctypes.cast(ctypes.cast(store, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    set_value = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_KEY), ctypes.POINTER(_VAR))(table[6])
    commit = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(table[7])
    release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])
    ok = True
    for pid, text in props:
        ok = set_value(store, ctypes.byref(_KEY(fmt, pid)), ctypes.byref(_VAR(31, 0, 0, 0, text, None))) == 0 and ok   # 31: a text
    commit(store)
    release(store)
    return ok


def _send(u, hwnd, msg, w, val):
    out = ctypes.c_size_t()
    u.SendMessageTimeoutW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(ctypes.c_size_t)]
    u.SendMessageTimeoutW(hwnd, msg, w, val, 2, 800, ctypes.byref(out))
    return out.value


def _load(u, ico, px):
    u.LoadImageW.restype = ctypes.c_void_p
    u.LoadImageW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    return u.LoadImageW(None, ico, 1, px, px, 0x10)


def dress(hwnd, icons, res, start=""):
    """Puts the icons and the identity on one window. icons: (big, small) handles from load_icons()."""
    u = ctypes.windll.user32
    props = [(3, res), (4, "GrabHawk")]
    if start:
        props.insert(0, (2, start))
    ok = _identity(hwnd, props + [(5, APP_ID)])
    for kind, h in ((1, icons[0]), (0, icons[1])):
        if h:
            _send(u, hwnd, WM_SETICON, kind, h)
    return ok


def load_icons(ico):
    u = ctypes.windll.user32
    big, small = max(32, u.GetSystemMetrics(11)), max(16, u.GetSystemMetrics(49))
    return _load(u, ico, big), _load(u, ico, small)


def wearing(hwnd, icons):
    return _send(ctypes.windll.user32, hwnd, WM_GETICON, 1, None) == icons[0]


def keep(find, ico, log=print):
    """Runs beside the app: dresses the window as soon as it is there, and again if the browser puts its own icon back."""
    if not sys.platform.startswith("win") or not os.path.isfile(ico):
        return
    try:
        icons = load_icons(ico)
        frozen = getattr(sys, "frozen", False)
        res = f"{sys.executable if frozen else ico},0"
        start = f'"{sys.executable}"' if frozen else ""
        t0, told = time.time(), False
        while icons[0]:
            for h in find():
                if not wearing(h, icons):
                    ok = dress(h, icons, res, start)
                    if not told:
                        log(f"window icon set ({'with' if ok else 'without'} taskbar identity)")
                        told = True
            time.sleep(0.4 if time.time() - t0 < 30 else 4)
    except Exception as ex:  # noqa: BLE001 - only the icon: the app works without it
        log(f"window icon: {type(ex).__name__}: {ex}")
