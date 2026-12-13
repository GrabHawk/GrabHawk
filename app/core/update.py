"""App updates: asks GitHub once a day whether a newer GrabHawk was published, and installs it when the person agrees.

Where the version comes from:
  core/build_info.json is written by packaging/stamp_build.py while the app is built. It holds the build's
  version (its UTC build time, for example 2026.11.24.0941) and the GitHub repository it came from.
  Running from source (no build_info.json) never checks: update with git instead.

What a release must contain (the GitHub workflow writes this for you):
  - a line "GrabHawk-version: 2026.11.24.0941" in the release text
  - for every file, a line "sha256 <64 hex>  <file name>"
  - GrabHawk-Setup.exe for the one-click Windows update (a copy named OmniGrab-Setup.exe and a line
    "OmniGrab-version: ..." are added too, so copies installed before the rename still find the update)

Safety:
  - Only https://api.github.com/repos/<repo>/releases/latest is asked, with a 10 s limit. Nothing about the person is sent.
  - The installer is only taken from https://github.com/<repo>/releases/download/..., checked against the
    sha256 in the release text, and run only when the person presses Update now.
  - Anywhere else (macOS, Linux, the portable zip) the release page opens in the browser instead.
"""
import hashlib
import json
import os
import re
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

FROZEN = getattr(sys, "frozen", False)
WIN = sys.platform.startswith("win")
_HERE = os.path.dirname(os.path.abspath(__file__))
_RES = getattr(sys, "_MEIPASS", os.path.dirname(_HERE))
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]{1,39}/[A-Za-z0-9_.-]{1,100}$")
VER_RE = re.compile(r"^\d{4}(\.\d{1,4}){1,4}$")
UA = {"User-Agent": "GrabHawk-updater", "Accept": "application/vnd.github+json"}
MAX_SETUP = 900 * 1024 * 1024

_lock = threading.Lock()
_cache = {"at": 0.0, "res": None}
_job = {"state": "idle", "pct": 0, "msg": ""}


def build_info():
    for p in (os.path.join(_RES, "core", "build_info.json"), os.path.join(_HERE, "build_info.json")):
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            v, r = str(d.get("version") or ""), str(d.get("repo") or "")
            return {"version": v if VER_RE.match(v) else "", "repo": r if REPO_RE.match(r) else ""}
        except (OSError, ValueError):
            continue
    return {"version": "", "repo": ""}


def vtuple(v):
    return tuple(int(x) for x in v.split(".")) if v and VER_RE.match(v) else ()


def _ctx():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _get(url, limit, timeout=10):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout, context=_ctx()) as r:  # nosec B310 - fixed https GitHub address
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("answer too large")
    return data


def _installed_with_setup():
    """True when this copy was installed by GrabHawk-Setup.exe (Inno Setup leaves unins000.exe next to the app)."""
    return WIN and FROZEN and os.path.exists(os.path.join(os.path.dirname(sys.executable), "unins000.exe"))


def check(force=False):
    """{'ok', 'enabled', 'current', 'latest', 'available', 'notes', 'page', 'one_click'}. Cached for 6 hours."""
    info = build_info()
    base = {"ok": True, "enabled": bool(info["version"] and info["repo"]), "current": info["version"] or "source",
            "latest": "", "available": False, "notes": "", "page": "", "one_click": False}
    if not base["enabled"]:
        return base
    with _lock:
        if not force and _cache["res"] and time.time() - _cache["at"] < 6 * 3600:
            return _cache["res"]
    try:
        rel = json.loads(_get(f"https://api.github.com/repos/{info['repo']}/releases/latest", 2_000_000))
        body = str(rel.get("body") or "")
        m = re.search(r"(?:GrabHawk|OmniGrab)-version:\s*([0-9.]+)", body)
        latest = m.group(1) if m and VER_RE.match(m.group(1)) else ""
        page = str(rel.get("html_url") or "")
        if not _from_repo(page, info["repo"], ""):
            page = f"https://github.com/{info['repo']}/releases/latest"
        notes = re.sub(r"(?im)^((?:GrabHawk|OmniGrab)-version:.*|sha256 .*)$", "", body)
        notes = "\n".join(l.rstrip() for l in notes.splitlines() if l.strip())[:1200]
        newer = bool(vtuple(latest)) and vtuple(latest) > vtuple(info["version"])
        setup = _setup_asset(rel, body, info["repo"])
        res = dict(base, latest=latest, available=newer, notes=notes, page=page,
                   one_click=bool(newer and setup and _installed_with_setup()))
    except Exception as ex:
        res = dict(base, ok=False, msg=f"Could not check for updates ({type(ex).__name__}).")
    with _lock:
        _cache.update(at=time.time(), res=res)
    return res


# The same repository under its earlier names: GitHub sends the old address on to the new one, and the release
# files then carry the new name. Only these fixed names are trusted, and only when the build came from one of them.
SAME_REPO = ("OmniGrab/OmniGrab", "OmniGrab/GrabHawk", "GrabHawk/GrabHawk")


def _from_repo(url, repo, part):
    names = SAME_REPO if repo in SAME_REPO else (repo,)
    return any(url.startswith(f"https://github.com/{n}/releases/{part}") for n in names)


def _setup_asset(rel, body, repo):
    # GrabHawk-Setup.exe first; OmniGrab-Setup.exe (the name before the rename) is still accepted.
    assets = sorted(rel.get("assets") or [], key=lambda a: not str(a.get("name") or "").startswith("GrabHawk"))
    for a in assets:
        name, url, size = str(a.get("name") or ""), str(a.get("browser_download_url") or ""), int(a.get("size") or 0)
        if not re.fullmatch(r"(?:GrabHawk|OmniGrab)(-[A-Za-z0-9.]+)?-Setup\.exe", name):
            continue
        if not _from_repo(url, repo, "download/") or not 0 < size <= MAX_SETUP:
            continue
        m = re.search(r"(?im)^sha256\s+([0-9a-f]{64})\s+" + re.escape(name) + r"\s*$", body)
        if m:
            return {"name": name, "url": url, "size": size, "sha256": m.group(1)}
    return None


def status():
    return dict(_job)


def install(log=print, quit_app=None):
    """Windows, installed with Setup: download the new Setup.exe, check its sha256, run it and close GrabHawk."""
    if _job["state"] == "downloading":
        return {"ok": True}
    info = build_info()
    if not (info["repo"] and _installed_with_setup()):
        return {"ok": False, "msg": "This copy can't update itself. The download page opens instead."}
    try:
        rel = json.loads(_get(f"https://api.github.com/repos/{info['repo']}/releases/latest", 2_000_000))
        asset = _setup_asset(rel, str(rel.get("body") or ""), info["repo"])
    except Exception as ex:
        return {"ok": False, "msg": f"Could not reach GitHub ({type(ex).__name__})."}
    if not asset:
        return {"ok": False, "msg": "The new version has no checked installer. The download page opens instead."}
    _job.update(state="downloading", pct=0, msg="")
    threading.Thread(target=_download_and_run, args=(asset, log, quit_app), daemon=True).start()
    return {"ok": True}


def _download_and_run(asset, log, quit_app):
    try:
        out = os.path.join(tempfile.mkdtemp(prefix="grabhawk-update-"), asset["name"])
        h, got = hashlib.sha256(), 0
        req = urllib.request.Request(asset["url"], headers={"User-Agent": UA["User-Agent"]})
        with urllib.request.urlopen(req, timeout=30, context=_ctx()) as r, open(out, "wb") as f:  # nosec B310 - GitHub release asset, sha256 checked
            final = r.geturl()
            if not re.match(r"^https://([a-z0-9-]+\.)*(github\.com|githubusercontent\.com)/", final):
                raise ValueError("unexpected download address")
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                got += len(chunk)
                if got > MAX_SETUP:
                    raise ValueError("file too large")
                h.update(chunk)
                f.write(chunk)
                _job["pct"] = min(99, int(got * 100 / max(asset["size"], 1)))
        if h.hexdigest() != asset["sha256"]:
            os.remove(out)
            raise ValueError("the file does not match its checksum, so it was not run")
        _job.update(state="installing", pct=100)
        log(f"update: running {asset['name']}")
        # The installer closes GrabHawk, replaces it and starts the new version.
        subprocess.Popen([out, "/SILENT", "/SP-", "/NOCANCEL", "/CLOSEAPPLICATIONS"], close_fds=True)  # nosec B603 - checked installer
        if quit_app:
            threading.Timer(1.5, quit_app).start()
    except Exception as ex:
        log(f"update failed: {type(ex).__name__}: {ex}")
        _job.update(state="error", msg=f"The update did not finish: {ex}")
