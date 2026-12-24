"""A playlist, a channel or a profile as a plain list of its videos, so a person can choose which ones to download."""
import re
import urllib.parse

import yt_dlp

MOST = 500
TAB = re.compile(r"/(videos|shorts|streams|live|releases|playlists|community)/?$", re.I)


def _name(url):
    """Some sites give no titles in a list (SoundCloud): the last words of the address are used then."""
    w = re.sub(r"[-_+]+", " ", urllib.parse.unquote(urllib.parse.urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1])).strip()
    return w[:1].upper() + w[1:] if re.search(r"[^\W\d_]{3}", w) else ""


def _rows(entries):
    for e in entries or []:
        if not isinstance(e, dict):
            continue
        if e.get("entries") is not None:
            yield from _rows(e["entries"])
            continue
        url = e.get("webpage_url") or e.get("url") or ""
        if not str(url).startswith("http"):
            url = e.get("original_url") or ""
        if not str(url).startswith("http"):
            continue
        thumbs = [t.get("url") for t in e.get("thumbnails") or [] if isinstance(t, dict) and t.get("url")]
        yield {"url": str(url), "title": (str(e.get("title") or "").strip() or _name(str(url)))[:200], "secs": int(e.get("duration") or 0),
               "thumb": str(e.get("thumbnail") or (thumbs[len(thumbs) // 2] if thumbs else ""))[:900]}


def read(url, opts=None, most=MOST):
    """{"title", "items", "more"}. A channel's front page is a list of tabs: its videos and shorts are read then."""
    o = {"quiet": True, "no_warnings": True, **(opts or {})}
    o.update({"skip_download": True, "extract_flat": "in_playlist", "noplaylist": False, "playlistend": most + 1})
    with yt_dlp.YoutubeDL(o) as ydl:
        info = ydl.extract_info(url, download=False) or {}
        rows = list(_rows(info.get("entries")))
        tabs = [r for r in rows if TAB.search(r["url"])]
        if rows and len(tabs) == len(rows):
            rows = []
            for t in [t for t in tabs if re.search(r"/(videos|shorts|streams)/?$", t["url"])][:3]:
                rows += list(_rows((ydl.extract_info(t["url"], download=False) or {}).get("entries")))
    seen, items = set(), []
    for r in rows:
        if r["url"] not in seen:
            seen.add(r["url"])
            items.append(r)
    return {"title": str(info.get("title") or "")[:200], "items": items[:most], "more": len(items) > most}
