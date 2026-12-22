"""Windows only: GrabHawk's own window.

The screen is a web page, drawn by WebView2 (part of Windows 11 and of almost every Windows 10). Here it sits in a window that
belongs to GrabHawk itself: its own icon and taskbar button, a title bar in the app's colours, one window at a time, and work
that carries on when the window is closed. When WebView2 is missing, or anything goes wrong, open_window() returns False and
the app opens in an Edge or Chrome window instead, as it always did."""
import ctypes
import os
import sys
import threading
import time

APP_ID = "GrabHawk.App"
DARK, LIGHT = ("#111215", "#f3f3f5"), ("#efede7", "#17181b")   # title bar, its text: the colour of the side panel
BACK = {"dark": "#0c0d0f", "light": "#f5f4f0"}
WIN = None            # the open window
HWND = 0
HIDDEN = False        # closed by the person while work goes on
STATE = {"theme": "dark", "box": None}

ASK = {
    "en": ("Work is still running", "Something is still being made.\n\nYes: close the window and finish it in the background.\nNo: stop it and quit."),
    "ro": ("Kaam abhi chal raha hai", "Kuch abhi ban raha hai.\n\nYes: window band ho jaye aur kaam peeche chalta rahe.\nNo: kaam rok do aur app band karo."),
    "ur": ("کام ابھی چل رہا ہے", "کچھ ابھی بن رہا ہے۔\n\nYes: ونڈو بند ہو جائے اور کام پیچھے چلتا رہے۔\nNo: کام روک دیں اور ایپ بند کریں۔"),
}


def runtime():
    """True when WebView2 is installed (the same registry keys Microsoft documents)."""
    import winreg
    key = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for root, base in ((winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\"), (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\"),
                       (winreg.HKEY_CURRENT_USER, "Software\\")):
        try:
            with winreg.OpenKey(root, base + key) as k:
                v = str(winreg.QueryValueEx(k, "pv")[0])
                if v and int(v.split(".")[0]) >= 100:
                    return True
        except (OSError, ValueError):
            continue
    return False


def is_dark(theme):
    if theme != "system":
        return theme != "light"
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except OSError:
        return True


def tint(theme=None):
    """The title bar in the app's own colours. Windows 10 only knows light and dark; Windows 11 takes the exact colour."""
    if theme:
        STATE["theme"] = theme
    if not HWND:
        return
    dark = is_dark(STATE["theme"])
    bar, ink = DARK if dark else LIGHT

    def put(attr, val):
        v = ctypes.c_int(val)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(HWND), attr, ctypes.byref(v), 4)

    def bgr(c):
        return int(c[5:7] + c[3:5] + c[1:3], 16)
    put(20, 1 if dark else 0)
    put(35, bgr(bar))
    put(36, bgr(ink))
    put(34, bgr(bar))


def show():
    """Brings the window back and to the front."""
    global HIDDEN
    if not WIN or not HWND:
        return False
    u = ctypes.windll.user32
    if HIDDEN:
        HIDDEN = False
        u.ShowWindow(ctypes.c_void_p(HWND), 5)
    if u.IsIconic(ctypes.c_void_p(HWND)):
        u.ShowWindow(ctypes.c_void_p(HWND), 9)
    u.SetForegroundWindow(ctypes.c_void_p(HWND))
    return True


def _tune(origin, log):
    """Small changes to how the page is hosted: right-click menu with Copy and Paste, reading the clipboard for the Paste
    button of our own page only, video in full screen, and no Python call for every single request the page makes."""
    from webview.platforms import edgechromium as ec
    from Microsoft.Web.WebView2.Core import CoreWebView2PermissionKind, CoreWebView2PermissionState, CoreWebView2WebResourceContext
    ready = ec.EdgeChrome.on_webview_ready

    def permission(_s, args):
        try:
            if args.PermissionKind == CoreWebView2PermissionKind.ClipboardRead and str(args.Uri).rstrip("/") == origin:
                args.State = CoreWebView2PermissionState.Allow
        except Exception as ex:  # noqa: BLE001 - Windows then asks the person instead
            log(f"window permission: {type(ex).__name__}")

    def on_ready(self, sender, args):
        ready(self, sender, args)
        if not args.IsSuccess:
            return
        core = sender.CoreWebView2

        def ask():
            core.PermissionRequested += permission

        def full():
            core.ContainsFullScreenElementChanged += lambda _s, _a: self.pywebview_window.toggle_fullscreen()
        steps = (
            lambda: setattr(core.Settings, "AreDefaultContextMenusEnabled", True),
            lambda: setattr(core.Settings, "IsPasswordAutosaveEnabled", False),
            lambda: core.RemoveWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All),
            ask,
            full,
        )
        for i, step in enumerate(steps):
            try:
                step()
            except Exception as ex:  # noqa: BLE001 - each one is only a nicety
                log(f"window step {i}: {type(ex).__name__}: {ex}")
        log("window: ready")
    ec.EdgeChrome.on_webview_ready = on_ready

    # The drawing engine stops when it believes nobody can see the window, and after "minimise, then bring it back" it can go on
    # believing that: the window stays empty. CalculateNativeWinOcclusion is that guess; it is switched off. pywebview has no
    # setting for this, so the start options are completed in the moment between their making and their use.
    made = []
    new_props, new_sem = ec.CoreWebView2CreationProperties, ec.Semaphore

    def props():
        made.append(new_props())
        return made[-1]

    def sem(n):
        if made:
            more = "--disable-features=ElasticOverscroll,CalculateNativeWinOcclusion"
            port = os.environ.get("GRABHAWK_CHECK_PORT", "")      # only for tests/windows_check.py
            if port.isdigit():
                more += f" --remote-debugging-port={port} --remote-allow-origins=http://127.0.0.1:{port}"
            made.pop().AdditionalBrowserArguments = more
        return new_sem(n)
    ec.CoreWebView2CreationProperties, ec.Semaphore = props, sem


def open_window(url, title, box, folder, settings, busy, saved, page_seen, log):
    """Shows the window and stays here until it is closed. False: it could not be opened, use a browser window.
    box: (x, y, width, height, maximised). busy(): is something being made? saved(box): called with the last size and place.
    page_seen(): has the window asked for the page yet?"""
    global WIN, HWND
    if not sys.platform.startswith("win"):
        return False
    try:
        if not runtime():
            log("window: no WebView2 on this computer, using the browser")
            return False
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        import webview
        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.settings["ALLOW_FILE_URLS"] = False
        STATE["theme"] = str(settings.get("theme") or "dark")
        x, y, w, h, big = box
        win = webview.create_window(title, url, width=w, height=h, x=x, y=y, min_size=(480, 480), maximized=bool(big),
                                    background_color=BACK["dark" if is_dark(STATE["theme"]) else "light"], text_select=True, zoomable=True)
        from webview.guilib import initialize
        initialize("edgechromium")   # loads the .NET parts now, so a problem shows here and not half way
        from webview.platforms import winforms
        if not winforms.is_chromium:     # an old .NET: it would fall back to Internet Explorer's engine
            raise RuntimeError("WebView2 cannot be used here")
        _tune(url.rstrip("/"), log)
    except BaseException as ex:  # noqa: BLE001 - a blocked .NET file raises odd things; the browser window still works
        log(f"window: {type(ex).__name__}: {str(ex)[:300]}")
        try:
            import webview
            webview.windows.clear()
        except Exception as ex2:  # noqa: BLE001 - it never loaded at all
            log(f"window: {type(ex2).__name__}")
        return False
    STATE["box"] = [x, y, w, h, 1 if big else 0]
    failed = []

    def resized(width, height):
        if not STATE["box"][4]:
            STATE["box"][2:4] = [int(width), int(height)]

    def moved(px, py):
        if not STATE["box"][4] and px > -20000:   # -32000: Windows' place for a minimised window
            STATE["box"][0:2] = [int(px), int(py)]

    def is_max():
        return bool(HWND and ctypes.windll.user32.IsZoomed(ctypes.c_void_p(HWND)))

    def closing():
        global HIDDEN
        STATE["box"][4] = 1 if is_max() else 0
        saved(list(STATE["box"]))
        if failed or not busy():
            return True
        head, text = ASK.get(str(settings.get("lang") or "en"), ASK["en"])
        got = ctypes.windll.user32.MessageBoxW(ctypes.c_void_p(HWND), text, head, 0x3 | 0x20)   # Yes, No, Cancel
        if got == 6:
            HIDDEN = True
            ctypes.windll.user32.ShowWindow(ctypes.c_void_p(HWND), 0)
            return False
        return got == 7

    def shown():
        global HWND
        try:
            HWND = int(win.native.Handle.ToInt64())
            tint()
            log("window: GrabHawk's own window is open")
        except Exception as ex:  # noqa: BLE001 - only the colours
            log(f"window shown: {type(ex).__name__}: {ex}")

    def back():
        """The window came back from the taskbar: if the page still thinks it is hidden, wake it up."""
        STATE["box"][4] = 1 if is_max() else 0
        time.sleep(0.35)
        try:
            if HIDDEN or ctypes.windll.user32.IsIconic(ctypes.c_void_p(HWND)) or win.evaluate_js("document.visibilityState") == "visible":
                return
            from System import Action
            view = win.native.browser.webview

            def blink():
                view.Visible = False
                view.Visible = True
            win.native.Invoke(Action(blink))
            log("window: woke the page")
        except Exception as ex:  # noqa: BLE001 - only a safety net
            log(f"window back: {type(ex).__name__}: {ex}")

    def guard():
        """A window that never asks for the page (a broken WebView2) is closed again, and the browser window opens."""
        t0 = time.time()
        while time.time() - t0 < 25:
            time.sleep(0.5)
            if page_seen():
                return
        log("window: the page never loaded, using the browser")
        failed.append(1)
        win.destroy()

    win.events.resized += resized
    win.events.moved += moved
    win.events.maximized += back
    win.events.restored += back
    win.events.closing += closing
    win.events.shown += shown
    WIN = win
    threading.Thread(target=guard, daemon=True).start()
    if os.environ.get("GRABHAWK_CHECK_PORT"):
        def lab():
            f = os.path.join(folder, "lab.txt")
            while True:
                time.sleep(0.2)
                if not os.path.exists(f):
                    continue
                todo = open(f).read().strip()
                os.remove(f)
                try:
                    from System import Action
                    from System.Drawing import Size
                    from System.Reflection import BindingFlags
                    import System.Windows.Forms as WF
                    form, view = win.native, win.native.browser.webview

                    def ctl():
                        t = view.GetType()
                        out = []
                        while t is not None:
                            for x in t.GetFields(BindingFlags.NonPublic | BindingFlags.Instance):
                                if "ontroller" in x.Name:
                                    out.append((x.Name, x.GetValue(view)))
                            t = t.BaseType
                        return out

                    def run():
                        if todo == "info":
                            log(f"lab info form {form.WindowState} {form.Visible} {form.ClientSize} view {view.Visible} {view.Bounds} {view.Handle} ctl {[(n, getattr(c, 'IsVisible', None), str(getattr(c, 'Bounds', None))) for n, c in ctl()]}")
                        elif todo == "blink":
                            view.Visible = False
                            WF.Application.DoEvents()
                            view.Visible = True
                        elif todo == "isvisible":
                            for n, c in ctl():
                                if c is not None:
                                    c.IsVisible = False
                                    WF.Application.DoEvents()
                                    c.IsVisible = True
                        elif todo == "notify":
                            for n, c in ctl():
                                if c is not None:
                                    c.NotifyParentWindowPositionChanged()
                        elif todo == "zero":
                            view.Dock = getattr(WF.DockStyle, "None")
                            view.Size = Size(10, 10)
                            WF.Application.DoEvents()
                            view.Dock = WF.DockStyle.Fill
                        elif todo == "front":
                            view.BringToFront()
                            form.Refresh()
                        elif todo == "readd":
                            form.Controls.Remove(view)
                            WF.Application.DoEvents()
                            form.Controls.Add(view)
                    form.Invoke(Action(run))
                    log(f"lab {todo} done")
                except Exception as ex:
                    log(f"lab {todo}: {type(ex).__name__}: {str(ex)[:200]}")
        threading.Thread(target=lab, daemon=True).start()
    try:
        webview.start(gui="edgechromium", private_mode=False, storage_path=os.path.join(folder, "webview"))
    except BaseException as ex:  # noqa: BLE001
        log(f"window: {type(ex).__name__}: {str(ex)[:300]}")
        failed.append(1)
    WIN, HWND = None, 0
    return not failed
