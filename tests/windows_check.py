"""Runs the built GrabHawk.exe on a real Windows desktop and looks at it: its own window opens (not a browser's), it wears
GrabHawk's icon, it keeps drawing against a side of the screen, a second start brings back the same window, the Clips page
loads inside it, and closing it ends the app. Used by the GitHub build; needs Pillow.
    python tests/windows_check.py dist/GrabHawk/GrabHawk.exe [browser]      browser: test the Edge/Chrome window instead"""
import ctypes
import json
import os
import subprocess
import sys
import time
from ctypes import wintypes

from PIL import ImageGrab

u = ctypes.windll.user32
u.SetProcessDPIAware()
BROWSER = len(sys.argv) > 2 and sys.argv[2] == "browser"
OUT = "check"
os.makedirs(OUT, exist_ok=True)
res = []


def check(name, ok, more=""):
    res.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f" ({more})" if more != "" else ""), flush=True)


def windows():
    out = []

    def each(h, _):
        if u.IsWindowVisible(h):
            c, t = ctypes.create_unicode_buffer(200), ctypes.create_unicode_buffer(300)
            u.GetClassNameW(h, c, 200)
            u.GetWindowTextW(h, t, 300)
            if t.value.endswith("GrabHawk") and c.value.startswith("Chrome_WidgetWin" if BROWSER else "WindowsForms"):
                out.append(h)
        return True
    u.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(each), 0)
    return out


def orange(im):
    p = im.convert("RGB").tobytes()
    return sum(1 for i in range(0, len(p), 3) if p[i] > 195 and 40 < p[i + 1] < 150 and p[i + 2] < 90)


def look(h, name):
    r = wintypes.RECT()
    u.GetWindowRect(h, ctypes.byref(r))
    im = ImageGrab.grab((r.left, r.top, r.right, r.bottom)).convert("RGB")
    ImageGrab.grab().convert("RGB").save(os.path.join(OUT, f"{'browser' if BROWSER else 'own'}-{name}.jpg"), quality=82)
    return im, (r.left, r.top, r.right, r.bottom), len(im.resize((200, 120)).getcolors(24000))


def click(h, x, y):
    r = wintypes.RECT()
    u.GetWindowRect(h, ctypes.byref(r))
    u.SetCursorPos(r.left + x, r.top + y)
    time.sleep(0.3)
    u.mouse_event(2, 0, 0, 0, 0)
    u.mouse_event(4, 0, 0, 0, 0)


home = os.path.expanduser("~/.grabhawk")
os.makedirs(home, exist_ok=True)
with open(os.path.join(home, "settings.json"), "w", encoding="utf-8") as f:   # past the language, terms and tours of a first start
    json.dump({"lang": "en", "accepted": True, "onboarded": True, "tours_off": True}, f)
env = dict(os.environ, **({"GRABHAWK_WINDOW": "browser"} if BROWSER else {}))
p = subprocess.Popen([sys.argv[1]], env=env)
w = []
for i in range(120):
    w = windows()
    if w:
        break
    time.sleep(0.5)
check("the browser window opens" if BROWSER else "GrabHawk's own window opens", w, f"{i * 0.5:.0f} s")
if w:
    h = w[0]
    time.sleep(12)
    sw, sh = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
    print("screen", sw, sh)
    u.SetForegroundWindow(h)
    time.sleep(1)
    im, box, n = look(h, "1-start")
    check("the window is on the screen", box[0] >= -10 and box[1] >= -10 and box[2] <= sw + 10 and box[3] <= sh + 10, box)
    check("the window is drawn", n > 60, f"{n} colours")
    u.SendMessageW.restype = ctypes.c_void_p
    check("the window has its own icon", u.SendMessageW(h, 0x7F, 1, 0) and u.SendMessageW(h, 0x7F, 0, 0))
    bar = ImageGrab.grab((0, sh - 48, sw, sh))
    check("the taskbar shows the orange hawk", orange(bar) > 60, f"{orange(bar)} orange dots")
    if not BROWSER:
        subprocess.Popen([sys.argv[1]], env=env).wait(30)
        time.sleep(3)
        check("opened twice, still one window", len(windows()) == 1 and p.poll() is None, len(windows()))
        u.ShowWindow(h, 6)
        time.sleep(1)
        subprocess.Popen([sys.argv[1]], env=env).wait(30)
        time.sleep(3)
        check("minimised, then opened again: it comes back", not u.IsIconic(h))
        before = im.resize((64, 48)).convert("L").tobytes()
        click(h, 34, 236)       # Clips: this screen is narrow, so the side panel shows icons only
        time.sleep(12)
        im, box, n = look(h, "2-clips")
        moved = sum(abs(a - b) > 12 for a, b in zip(before, im.resize((64, 48)).convert("L").tobytes()))
        check("the Clips page opens", n > 60 and moved > 150, f"{n} colours, {moved} of 3072 dots changed")
    for name, x in (("left", 0), ("right", sw // 2)):
        u.ShowWindow(h, 9)
        u.MoveWindow(h, x, 0, sw // 2, sh - 48, True)
        time.sleep(4)
        im, box, n = look(h, f"3-{name}")
        check(f"put against the {name} side it is still drawn", n > 60, f"{n} colours, {box}")
        check(f"the app is alive on the {name} side", windows() and p.poll() is None)
    if not BROWSER:
        check("it fits a half screen", box[2] - box[0] <= sw // 2 + 16, box)
        u.PostMessageW(h, 0x10, 0, 0)      # WM_CLOSE
        for i in range(30):
            if p.poll() is not None:
                break
            time.sleep(0.5)
        check("closing the window ends the app", p.poll() is not None, f"{i * 0.5:.0f} s")
        t0 = time.time()
        p = subprocess.Popen([sys.argv[1]], env=env)      # the second start is the one people have every day
        while time.time() - t0 < 40 and not windows():
            time.sleep(0.1)
        t1 = time.time() - t0
        while time.time() - t0 < 40 and windows() and look(windows()[0], "4-again")[2] < 400:
            time.sleep(0.2)
        check("the second start", windows() and time.time() - t0 < 20, f"window after {t1:.1f} s, page after {time.time() - t0:.1f} s")
log = os.path.join(home, "grabhawk.log")
if os.path.isfile(log):
    print("--- log\n" + open(log, encoding="utf-8", errors="replace").read()[-2500:])
if p.poll() is None:
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
if not BROWSER:      # one small picture in the log, so a look needs no download
    import base64
    import glob
    from PIL import Image
    fs = sorted(glob.glob(os.path.join(OUT, "own-*.jpg")))
    sheet = Image.new("RGB", (840, 315 * ((len(fs) + 1) // 2)))
    for i, f in enumerate(fs):
        sheet.paste(Image.open(f).resize((420, 315)), (i % 2 * 420, i // 2 * 315))
    sheet.save(os.path.join(OUT, "all.jpg"), quality=45)
    b = base64.b64encode(open(os.path.join(OUT, "all.jpg"), "rb").read()).decode()
    for i in range(0, len(b), 4000):
        print("PIC " + b[i:i + 4000])
print(f"{res.count(True)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
