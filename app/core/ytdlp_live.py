"""Keeps yt-dlp fresh in the built app, where pip cannot run.

Sites change often and an old yt-dlp then stops working. Once a day (quietly, in the background) this asks GitHub for
the newest yt-dlp release. When it is newer than the one in use, it downloads the official pure-Python build
(the release asset named "yt-dlp", a zip of the yt_dlp package), checks it against the release's SHA2-256SUMS and
keeps it in ~/.grabhawk/ytdlp/. The next time GrabHawk starts, activate() loads yt_dlp from that file instead of the
copy inside the app. If that file is broken, GrabHawk falls back to its own copy and removes the file.

activate() must run before anything imports yt_dlp.
"""
import hashlib
import importlib.abc
import importlib.machinery
import json
import os
import re
import ssl
import sys
import time
import urllib.request
import zipfile
import zipimport

def _data_dir():
    """~/.grabhawk; a copy used before the rename keeps its ~/.omnigrab folder (videos, clips, settings stay where they are)."""
    home = os.path.expanduser("~")
    new, old = os.path.join(home, ".grabhawk"), os.path.join(home, ".omnigrab")
    return old if os.path.isdir(old) and not os.path.exists(new) else new


HOME = os.path.join(_data_dir(), "ytdlp")
ZIP = os.path.join(HOME, "yt-dlp.zip")
META = os.path.join(HOME, "version.json")
API = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"
DL = "https://github.com/yt-dlp/yt-dlp/releases/download/{tag}/{name}"
UA = {"User-Agent": "GrabHawk", "Accept": "application/vnd.github+json"}
TAG_RE = re.compile(r"^\d{4}\.\d{2}\.\d{2}(\.\d+)?$")
ACTIVE = {"from": "app", "version": ""}


class _Finder(importlib.abc.MetaPathFinder):
    """Serves yt_dlp and its submodules from the downloaded zip, ahead of the copy built into the app."""

    def __init__(self, path):
        self.path = path

    def find_spec(self, name, path=None, target=None):
        if name != "yt_dlp" and not name.startswith("yt_dlp."):
            return None
        parts = name.split(".")
        where = os.path.join(self.path, *parts[:-1])
        try:
            return zipimport.zipimporter(where).find_spec(name)
        except (zipimport.ZipImportError, OSError):
            return None


def _vt(v):
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return ()


def _valid(path):
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            if "yt_dlp/__init__.py" not in names or "yt_dlp/version.py" not in names:
                return ""
            m = re.search(r"__version__\s*=\s*'([\d.]+)'", z.read("yt_dlp/version.py").decode("utf-8", "replace"))
            return m.group(1) if m else ""
    except (zipfile.BadZipFile, OSError, KeyError):
        return ""


def activate(bundled_version=""):
    """Use the downloaded yt-dlp when it is valid and newer than the bundled one. Returns the version in use or ""."""
    if not os.path.isfile(ZIP):
        return ""
    ver = _valid(ZIP)
    if not ver or (bundled_version and _vt(ver) <= _vt(bundled_version)):
        return ""
    sys.meta_path.insert(0, _Finder(ZIP))
    ACTIVE.update({"from": "update", "version": ver})
    return ver


def deactivate():
    """Undo activate() after a failed import, and drop the broken file."""
    sys.meta_path[:] = [f for f in sys.meta_path if not isinstance(f, _Finder)]
    for k in [k for k in sys.modules if k == "yt_dlp" or k.startswith("yt_dlp.")]:
        del sys.modules[k]
    ACTIVE.update({"from": "app", "version": ""})
    try:
        os.remove(ZIP)
    except OSError:
        pass


def bundled_version():
    """The version of the yt-dlp built into the app, read without importing it."""
    try:
        spec = importlib.machinery.PathFinder.find_spec("yt_dlp")
        loc = spec and spec.submodule_search_locations and list(spec.submodule_search_locations)
        if loc:
            with open(os.path.join(loc[0], "version.py"), encoding="utf-8") as f:
                m = re.search(r"__version__\s*=\s*'([\d.]+)'", f.read())
                return m.group(1) if m else ""
    except (OSError, AttributeError, ImportError, ValueError):
        pass
    return ""


def _ctx():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001 - certifi is optional
        return ssl.create_default_context()


def _get(url, limit, timeout=20):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout, context=_ctx()) as r:  # nosec B310 - fixed https GitHub address
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("answer too large")
    return data


def latest_tag():
    """The newest release tag: from the GitHub API, or (when that is busy or blocked) from where /releases/latest leads."""
    try:
        return str(json.loads(_get(API, 2_000_000)).get("tag_name", ""))
    except Exception:  # noqa: BLE001 - fall back to where the "latest" download address leads
        seen = []

        class _Note(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                seen.append(newurl)
                return super().redirect_request(req, fp, code, msg, headers, newurl)

        opener = urllib.request.build_opener(_Note, urllib.request.HTTPSHandler(context=_ctx()))
        req = urllib.request.Request("https://github.com/yt-dlp/yt-dlp/releases/latest/download/SHA2-256SUMS", headers=UA, method="HEAD")
        with opener.open(req, timeout=20) as r:  # nosec B310 - fixed https GitHub address
            r.read(0)
        for u in seen:
            m = re.search(r"/releases/download/([^/]+)/", u)
            if m:
                return m.group(1)
        return ""


def fetch(current_version, log=lambda m: None, force=False):
    """Download a newer yt-dlp when there is one. Returns {"ok", "version", "msg"}. Safe to call from a thread."""
    os.makedirs(HOME, exist_ok=True)
    try:
        meta = json.load(open(META, encoding="utf-8"))
    except (OSError, ValueError):
        meta = {}
    if not force and time.time() - float(meta.get("checked", 0)) < 20 * 3600:
        return {"ok": True, "version": current_version, "msg": "Checked today"}
    tag = latest_tag()
    meta["checked"] = time.time()
    json.dump(meta, open(META, "w", encoding="utf-8"))
    if not TAG_RE.match(tag):
        return {"ok": False, "version": current_version, "msg": "Unexpected answer from GitHub"}
    if _vt(tag) <= _vt(current_version):
        return {"ok": True, "version": current_version, "msg": "yt-dlp is up to date"}
    sums = _get(DL.format(tag=tag, name="SHA2-256SUMS"), 200_000).decode("utf-8", "replace")
    want = ""
    for line in sums.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == "yt-dlp":
            want = parts[0].lower()
    if not re.fullmatch(r"[0-9a-f]{64}", want):
        return {"ok": False, "version": current_version, "msg": "No checksum for the new yt-dlp"}
    data = _get(DL.format(tag=tag, name="yt-dlp"), 60_000_000, timeout=120)
    if hashlib.sha256(data).hexdigest() != want:
        return {"ok": False, "version": current_version, "msg": "The download did not match its checksum"}
    tmp = ZIP + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    ver = _valid(tmp)
    if not ver:
        os.remove(tmp)
        return {"ok": False, "version": current_version, "msg": "The download was not a yt-dlp package"}
    os.replace(tmp, ZIP)
    meta.update({"version": ver, "tag": tag, "got": time.time()})
    json.dump(meta, open(META, "w", encoding="utf-8"))
    log(f"yt-dlp {ver} downloaded; it is used from the next start")
    return {"ok": True, "version": ver, "msg": "new", "restart": True}
