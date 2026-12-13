"""Trend titles: what Shorts in a creator's niche are doing well this week, from the official YouTube Data API.

Optional. With a YouTube Data API key of your own (Google Cloud console, "YouTube Data API v3", free daily
quota), GrabHawk looks once a day per niche at the most viewed Shorts of the last 7 days and hands their
titles to the AI as a tone guide (niches.rules). Without a key nothing is fetched and nothing changes.

Cost: one search (100 quota units) per niche per day. The key is stored in this user's data folder and is
never sent back to the page.
"""
import json
import re
import threading
import time
from datetime import datetime, timedelta, timezone

import httpx

from . import config, ctx

API = "https://www.googleapis.com/youtube/v3/search"
DAY = 86400
_lock = threading.Lock()
_busy: set = set()

# What to search for when a creator has no game set. Kept short: the API matches titles and descriptions.
QUERY = {"auto": "", "gaming": "gaming moments", "irl": "irl stream moments", "podcast": "podcast clips",
         "education": "tips tutorial", "sports": "highlights", "custom": ""}


def _file():
    return config.user_dir(ctx.uid()) / "trends.json"


def _load() -> dict:
    try:
        d = json.loads(_file().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d: dict):
    f = _file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d), encoding="utf-8")
    tmp.replace(f)


def public() -> dict:
    d = _load()
    return {"has_key": bool(d.get("key")), "queries": {q: {"at": v.get("at"), "titles": v.get("titles", [])[:8]}
                                                    for q, v in (d.get("cache") or {}).items()}}


def set_key(key: str | None) -> dict:
    """Save or remove the API key. A key is checked once before it is kept."""
    with _lock:
        d = _load()
        if not key:
            d.pop("key", None)
            d["cache"] = {}
            _save(d)
            return public()
        key = key.strip()
        if not re.fullmatch(r"[A-Za-z0-9_\-]{20,80}", key):
            raise ValueError("That does not look like a YouTube Data API key (it usually starts with AIza).")
        _search(key, "shorts", max_results=1)          # raises with a readable reason if Google refuses it
        d["key"], d["cache"] = key, {}
        _save(d)
    return public()


def _search(key: str, q: str, max_results: int = 12) -> list:
    after = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    r = httpx.get(API, timeout=15, params={
        "key": key, "part": "snippet", "type": "video", "videoDuration": "short", "order": "viewCount",
        "publishedAfter": after, "maxResults": max_results, "q": (q + " #shorts").strip(), "relevanceLanguage": "en",
        "safeSearch": "moderate"})
    if r.status_code != 200:
        try:
            msg = r.json()["error"]["message"]
        except Exception:  # noqa: BLE001
            msg = f"HTTP {r.status_code}"
        raise RuntimeError(f"YouTube said: {re.sub('<[^>]+>', '', str(msg))[:200]}")
    out = []
    for it in r.json().get("items", []):
        t = re.sub(r"&(amp|quot|#39|lt|gt);", lambda m: {"amp": "&", "quot": '"', "#39": "'", "lt": "", "gt": ""}[m.group(1)],
                   str(it.get("snippet", {}).get("title", "")))
        t = re.sub(r"(?i)https?://\S+|#\w+|@\w+", "", t).strip()
        if 8 <= len(t) <= 120:
            out.append(t)
    return out


def _query_for(c: dict) -> str:
    game = str(c.get("game") or "").strip()
    q = game or QUERY.get(c.get("niche") or "auto", "")
    if not q and c.get("niche") == "custom":
        q = " ".join(str(c.get("niche_notes") or "").split()[:4])
    return re.sub(r"[^\w\s\-']", " ", q)[:60].strip()


def titles_for(c: dict) -> list:
    """Cached titles for this creator's niche. A stale or missing entry is refreshed in the background, so the
    AI call that asked never waits on Google."""
    d = _load()
    key, q = d.get("key"), _query_for(c or {})
    if not key or not q:
        return []
    hit = (d.get("cache") or {}).get(q) or {}
    if time.time() - float(hit.get("at") or 0) > DAY and q not in _busy:
        uid = ctx.uid()
        _busy.add(q)
        threading.Thread(target=_refresh, args=(uid, key, q), daemon=True).start()
    return list(hit.get("titles") or [])[:8]


def _refresh(uid: str, key: str, q: str):
    try:
        with ctx.as_user(uid):
            titles = _search(key, q)
            with _lock:
                d = _load()
                d.setdefault("cache", {})[q] = {"at": time.time(), "titles": titles}
                d["cache"] = dict(sorted(d["cache"].items(), key=lambda kv: -kv[1]["at"])[:20])
                _save(d)
    except Exception:  # noqa: BLE001
        pass   # no internet or quota used up: try again on the next clip, the AI works fine without it
    finally:
        _busy.discard(q)
