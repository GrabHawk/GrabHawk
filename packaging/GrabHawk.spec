# PyInstaller recipe for GrabHawk on Windows, macOS and Linux. The "Install on Windows/Mac/Linux" files in the main folder use it:
#   python -m PyInstaller --noconfirm --clean packaging/GrabHawk.spec
# Set GRABHAWK_ONEFILE=1 for a single file instead of a folder (Windows and Linux).
import os, sys
from PyInstaller.utils.hooks import collect_all, collect_submodules

HERE = os.path.dirname(os.path.abspath(SPECPATH))   # the GrabHawk folder (this file is in packaging/)
APP = os.path.join(HERE, "app")                     # all of the app's code and screen
CK = os.path.join(APP, "clipping", "engine")
datas = [
    (os.path.join(APP, "ui.html"), "."),
    (os.path.join(APP, "assets"), "assets"),   # the window and taskbar icon
    (os.path.join(APP, "core", "lang_packs"), os.path.join("core", "lang_packs")),
]
if os.path.exists(os.path.join(APP, "core", "build_info.json")):   # version + update source, written by packaging/stamp_build.py
    datas.append((os.path.join(APP, "core", "build_info.json"), "core"))
datas += [
    # The clip studio looks for its pages and caption fonts next to its code (studio/), which is the bundle's top folder
    (os.path.join(CK, "web"), "web"),
    (os.path.join(CK, "studio", "fonts"), os.path.join("studio", "fonts")),
    (os.path.join(CK, "studio", "sample"), os.path.join("studio", "sample")),     # the sample video of the first page
    (os.path.join(CK, "studio", "face.npz"), "studio"),                            # the face finder of "Follow the speaker"
    (os.path.join(CK, "studio", "face.LICENSE.txt"), "studio"),
]
binaries = []
WINDOW = ["clr", "clr_loader", "webview.platforms.winforms", "webview.platforms.edgechromium"] if sys.platform == "win32" else []   # its own window
hidden = WINDOW + collect_submodules("studio") + collect_submodules("uvicorn") + collect_submodules("sqlalchemy.dialects.sqlite") + [
    "multipart", "python_multipart", "core", "download", "convert", "subtitles", "posting", "clipping"]
for pkg in ("yt_dlp", "yt_dlp_ejs", "sherpa_onnx", "soundfile", "_soundfile_data", "fastapi", "starlette", "anyio", "httpx", "httpcore",
            "pypdfium2", "pypdfium2_raw", "pi_heif"):
    try:
        d, b, h = collect_all(pkg)
        datas += d; binaries += b; hidden += h
    except Exception as ex:  # a package that is not installed: the build says so and goes on
        print(f"GrabHawk.spec: skipping {pkg}: {ex}")

a = Analysis([os.path.join(APP, "grabhawk.py")], pathex=[APP, CK], binaries=binaries, datas=datas, hiddenimports=hidden,
             excludes=["faster_whisper", "ctranslate2", "av", "psycopg", "psycopg_binary", "tkinter", "cv2"], noarchive=False)
pyz = PYZ(a.pure)
icon = os.path.join(APP, "assets", "icon.ico")
MAC = sys.platform == "darwin"
# Windows: a start-up picture shows the moment GrabHawk.exe is opened, before Python has even loaded, so people can see
# it is starting. The app closes it once its window is up (close_splash in app/grabhawk.py). It needs Tcl/Tk, which the
# normal Python for Windows has; if this build machine has none, the app is simply built without the picture.
splash = None
if sys.platform == "win32":
    try:
        splash = Splash(os.path.join(HERE, "packaging", "splash.png"), binaries=a.binaries, datas=a.datas,
                        text_pos=(224, 270), text_size=9, text_color="#8d929b", text_default="Starting GrabHawk...")
    except BaseException as ex:  # noqa: BLE001 - SystemExit too: PyInstaller stops with it when Tcl/Tk is missing
        print(f"GrabHawk.spec: no start-up picture ({ex})")
        splash = None
sp = [splash, splash.binaries] if splash else []
if os.environ.get("GRABHAWK_ONEFILE") == "1" and not MAC:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, *sp, name="GrabHawk", console=False, icon=icon, upx=False)
else:
    exe = EXE(pyz, a.scripts, *([splash] if splash else []), [], exclude_binaries=True, name="GrabHawk", console=False, icon=icon, upx=False)
    coll = COLLECT(exe, a.binaries, a.datas, *([splash.binaries] if splash else []), name="GrabHawk", upx=False)
    if MAC:   # macOS: a normal GrabHawk.app you can drag into Applications (Pillow turns icon.ico into the Mac icon)
        app = BUNDLE(coll, name="GrabHawk.app", icon=icon, bundle_identifier="app.grabhawk",
                     info_plist={"CFBundleName": "GrabHawk", "CFBundleDisplayName": "GrabHawk", "NSHighResolutionCapable": True})
