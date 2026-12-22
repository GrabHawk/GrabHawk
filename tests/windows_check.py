"""Runs the built GrabHawk.exe on a real Windows desktop and looks at it: the window opens, it wears GrabHawk's icon,
and it keeps drawing when it is put against a side of the screen. Used by the GitHub build; needs Pillow.
    python tests/windows_check.py dist/GrabHawk/GrabHawk.exe"""
import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes

from PIL import ImageGrab

u = ctypes.windll.user32
u.SetProcessDPIAware()
res = []


def check(name, ok, more=""):
    res.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f" ({more})" if more != "" else ""), flush=True)


def windows():
    out = []

    def each(h, _):
        if u.IsWindowVisible(h):
            c, t = ctypes.create_unicode_buffer(64), ctypes.create_unicode_buffer(300)
            u.GetClassNameW(h, c, 64)
            u.GetWindowTextW(h, t, 300)
            if c.value.startswith("Chrome_WidgetWin") and t.value.endswith("GrabHawk"):
                out.append(h)
        return True
    u.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(each), 0)
    return out


def orange(im):
    return sum(1 for r, g, b in im.convert("RGB").getdata() if r > 195 and 40 < g < 150 and b < 90)


def look(h):
    r = wintypes.RECT()
    u.GetWindowRect(h, ctypes.byref(r))
    im = ImageGrab.grab((r.left, r.top, r.right, r.bottom)).convert("RGB")
    s = im.resize((96, 36)).convert("L")
    for y in range(36):
        print("".join(" .:-=+*#%@"[min(9, s.getpixel((x, y)) // 24)] for x in range(96)))
    return im, (r.left, r.top, r.right, r.bottom), len(set(im.resize((200, 120)).getdata()))


p = subprocess.Popen([sys.argv[1]])
w = []
for i in range(120):
    w = windows()
    if w:
        break
    time.sleep(0.5)
check("the window opens", w, f"{i * 0.5:.0f} s")
if w:
    h = w[0]
    time.sleep(14)
    sw, sh = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
    print("screen", sw, sh)
    u.SetForegroundWindow(h)
    time.sleep(1)
    im, box, n = look(h)
    check("the window is on the screen", box[0] >= -10 and box[1] >= -10 and box[2] <= sw + 10 and box[3] <= sh + 10, box)
    check("the window is drawn", n > 60, f"{n} colours")
    u.SendMessageW.restype = ctypes.c_void_p
    check("the window has its own icon", u.SendMessageW(h, 0x7F, 1, 0) and u.SendMessageW(h, 0x7F, 0, 0))
    bar = ImageGrab.grab((0, sh - 48, sw, sh))
    check("the taskbar shows the orange hawk", orange(bar) > 60, f"{orange(bar)} orange dots")
    for name, x in (("left", 0), ("right", sw // 2)):
        u.ShowWindow(h, 9)
        u.MoveWindow(h, x, 0, sw // 2, sh - 48, True)
        time.sleep(4)
        im, box, n = look(h)
        check(f"put against the {name} side it is still drawn", n > 60, f"{n} colours, {box}")
        check(f"the app is alive on the {name} side", windows() and p.poll() is None)
log = os.path.expanduser("~/.grabhawk/grabhawk.log")
if os.path.isfile(log):
    print("--- log\n" + open(log, encoding="utf-8", errors="replace").read()[-2500:])
subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
print(f"{res.count(True)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
