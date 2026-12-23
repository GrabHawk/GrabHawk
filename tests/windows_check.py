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


class Page:
    """Talks to the page inside the window (Chrome DevTools protocol), so the check can read what is really there."""

    def __init__(self, port=9333):
        import urllib.request

        import websocket
        tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=10))
        print("pages:", [(t["type"], t["title"], t["url"][:60]) for t in tabs])
        t = next(t for t in tabs if t["type"] == "page" and "127.0.0.1" in t["url"])
        self.ws, self.n, self.events = websocket.create_connection(t["webSocketDebuggerUrl"], timeout=20, origin=f"http://127.0.0.1:{port}"), 0, []
        for d in ("Inspector", "Runtime", "Log", "Network"):
            self.call(d + ".enable")

    def call(self, method, **params):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            m = json.loads(self.ws.recv())
            if m.get("id") == self.n:
                return m.get("result") or m
            if m.get("method") in ("Inspector.targetCrashed", "Runtime.exceptionThrown", "Log.entryAdded", "Inspector.detached"):
                self.events.append(json.dumps(m)[:400])

    def js(self, code):
        r = self.call("Runtime.evaluate", expression=code, returnByValue=True, awaitPromise=True)
        return (r.get("result") or {}).get("value", str(r)[:300])


home = os.path.expanduser("~/.grabhawk")
os.makedirs(home, exist_ok=True)
with open(os.path.join(home, "settings.json"), "w", encoding="utf-8") as f:   # past the language, terms and tours of a first start
    json.dump({"lang": "en", "accepted": True, "onboarded": True, "tours_off": True}, f)
env = dict(os.environ, GRABHAWK_CHECK_PORT="9333", **({"GRABHAWK_WINDOW": "browser"} if BROWSER else {}))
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
    check("the window is drawn", n > 1100, f"{n} colours")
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
        im, box, n = look(h, "2-back")
        check("minimised, then opened again: it comes back", not u.IsIconic(h) and n > 1100, f"{n} colours")
        few = []
        for k in range(4):
            u.ShowWindow(h, 6)
            time.sleep(2)
            u.ShowWindow(h, 9)         # the way the taskbar does it
            time.sleep(1.5)
            few.append(look(h, "2-back2")[2])
        check("minimised and back, four times", min(few) > 1100, few)
        u.ShowWindow(h, 3)
        time.sleep(2)
        u.ShowWindow(h, 6)
        time.sleep(2)
        u.ShowWindow(h, 9)
        time.sleep(1.5)
        im, box, n = look(h, "2-back3")
        check("the same with the window filling the screen", n > 1100 and box[2] - box[0] >= sw, f"{n} colours, {box}")
        u.ShowWindow(h, 1)
        time.sleep(1)
        try:
            pg = Page()
            for k, name in enumerate(("download", "convert", "subtitles", "queue", "history", "settings", "clips")):
                pg.js(f"showPage('{name}')")
                time.sleep(10 if name == "clips" else 2)
                im, box, n = look(h, f"2{'abcdefg'[k]}-{name}")
                t = pg.js("JSON.stringify([document.querySelector('.main').dataset.page,document.querySelector('.page.on').innerText.length,"
                          "Math.round(document.querySelector('.rail2').getBoundingClientRect().width),innerWidth,innerHeight,document.visibilityState,"
                          "[...document.querySelectorAll('iframe')].map(f=>[f.hidden,f.src.slice(0,40),f.offsetWidth,f.offsetHeight])])")
                check(f"the {name} page is on the screen", n > 1100, f"{n} colours, {t}")
            got = pg.js("(()=>{showPage('subtitles');SB.path='x.mp4';SB.info={name:'x.mp4',duration:5,has_video:true};const r=[1,2,3].map(()=>{sbRender();"
                        "return $('p-subtitles').classList.contains('edit')});SB.path='';SB.info=null;sbRender();return r.join()})()")
            check("a new video opens its page, not an empty editor", got == "false,false,false", got)
            click(h, 40, 149)      # and with a real mouse click: Home in the narrow side panel
            time.sleep(3)
            check("a real click works", '"home"' in str(pg.js("JSON.stringify(document.querySelector('.main').dataset.page)")))
            if not BROWSER:        # and then the real work: a download, conversions, subtitles and clips from a real video
                import real_files
                real_files.run(pg.js, check, os.path.join(os.path.expanduser("~"), "Videos", "GrabHawk real files"))
                sys.path.insert(0, "app")
                from core import notify
                check("Windows takes GrabHawk's messages", notify.show("GrabHawk", "Finished", os.path.abspath("app/assets/icon.ico"), 3))
            print("events:", *pg.events, sep="\n  ")
        except Exception as ex:  # noqa: BLE001 - said below, and the check fails
            check("the pages can be looked at", False, f"{type(ex).__name__}: {ex}")
    for name, x in (("left", 0), ("right", sw // 2)):
        u.ShowWindow(h, 9)
        u.MoveWindow(h, x, 0, sw // 2, sh - 48, True)
        time.sleep(4)
        im, box, n = look(h, f"3-{name}")
        check(f"put against the {name} side it is still drawn", n > (60 if BROWSER else 1100), f"{n} colours, {box}")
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
    for i, f in enumerate(fs[:16]):
        sheet.paste(Image.open(f).resize((420, 315)), (i % 2 * 420, i // 2 * 315))
    sheet.save(os.path.join(OUT, "all.jpg"), quality=45)
    b = base64.b64encode(open(os.path.join(OUT, "all.jpg"), "rb").read()).decode()
    for i in range(0, len(b), 4000):
        print("PIC " + b[i:i + 4000])
print(f"{res.count(True)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
