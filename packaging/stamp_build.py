"""Writes app/core/build_info.json before PyInstaller runs, so the built app knows its version and where updates come from.

version: the build time in UTC (2026.11.24.0941). Every new build is newer than the one before, so there is
         no version number to remember to change.
repo:    the GitHub repository (owner/name), in this order:
         1. GRABHAWK_REPO, if set   2. GITHUB_REPOSITORY (set by GitHub Actions)   3. the git "origin" remote
         4. GrabHawk's own repository (DEFAULT_REPO), so a copy built from the downloaded zip still gets updates.
         GRABHAWK_REPO=none builds a copy that never checks.
ytdlp:   the yt-dlp version built in, so a newer one downloaded later (core/ytdlp_live.py) is only used while it is newer.
"""
import json
import os
import re
import subprocess  # nosec B404 - only "git remote get-url origin"
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_REPO = "OmniGrab/OmniGrab"


def repo():
    if (os.environ.get("GRABHAWK_REPO") or "").strip().lower() == "none":
        return ""
    for v in (os.environ.get("GRABHAWK_REPO"), os.environ.get("GITHUB_REPOSITORY")):
        if v and re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", v.strip()):
            return v.strip()
    try:
        url = subprocess.run(["git", "remote", "get-url", "origin"], cwd=ROOT, capture_output=True, text=True,  # nosec B603 B607
                             timeout=10).stdout.strip()
        m = re.search(r"github\.com[:/]([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(\.git)?/?$", url)
        if m:
            return f"{m.group(1)}/{m.group(2)}"
    except (OSError, subprocess.SubprocessError):
        pass
    return DEFAULT_REPO


def ytdlp_version():
    try:
        from yt_dlp.version import __version__
        return __version__
    except ImportError:
        return ""


def main():
    info = {"version": os.environ.get("GRABHAWK_VERSION") or datetime.now(timezone.utc).strftime("%Y.%m.%d.%H%M"),
            "repo": repo(), "ytdlp": ytdlp_version()}
    with open(os.path.join(ROOT, "app", "core", "build_info.json"), "w", encoding="utf-8") as f:
        json.dump(info, f)
    print(f"GrabHawk build {info['version']}" + (f", updates from github.com/{info['repo']}" if info["repo"]
          else " (no GitHub repository found, so this build will not check for updates)"))
    if "--print-version" in sys.argv:
        print(info["version"], file=sys.stderr)


if __name__ == "__main__":
    main()
