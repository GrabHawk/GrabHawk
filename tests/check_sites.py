"""Asks every big site for one of its videos, the way GrabHawk does (with yt-dlp), and says which ones broke. Runs every morning on
GitHub (.github/workflows/check-sites.yml), so a site that changed is noticed before people write in.

The links are yt-dlp's own test links, so nobody has to keep a list. A site that wants a login or turns away computers in a data
centre (YouTube often does) is noted, but is no failure: that says nothing about a person's own computer.
    python tests/check_sites.py [site ...]"""
import os
import sys

import yt_dlp
from yt_dlp.extractor import get_info_extractor
from yt_dlp.utils import ExtractorError, YoutubeDLError

SITES = {"YouTube": "Youtube", "TikTok": "TikTok", "Instagram": "Instagram", "Facebook": "Facebook", "X (Twitter)": "Twitter", "Reddit": "Reddit",
         "Vimeo": "Vimeo", "Dailymotion": "Dailymotion", "Twitch": "TwitchVod", "Pinterest": "Pinterest", "SoundCloud": "Soundcloud", "Kick": "KickVOD",
         "Rumble": "Rumble", "Bilibili": "BiliBili", "Streamable": "Streamable"}
ALWAYS = {"YouTube": ["https://www.youtube.com/watch?v=jNQXAC9IVRw"]}
DOOR = ("log in", "login", "sign in", "not a bot", "cookies", "rate-limit", "rate limit", "429", "403", "forbidden", "captcha", "blocked", "ip address",
        "not available in your", "geo", "age-restricted", "impersonat", "empty media response")
GONE = ("404", "unavailable", "removed", "deleted", "not exist", "no longer", "private", "410", "suspended", "expired")


def links(name):
    out = list(ALWAYS.get(name, []))
    try:
        for t in get_info_extractor(SITES[name]).get_testcases(include_onlymatching=False):
            if not t.get("skip") and not t.get("playlist") and not t.get("playlist_mincount") and str(t["url"]).startswith("http"):
                out.append(t["url"])
    except (KeyError, AttributeError) as e:
        print(f"  {name}: no test links ({e})")
    return out[:6]


def ask(url):
    """"" when the site gave a video that can be downloaded, else what went wrong."""
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "noplaylist": True, "socket_timeout": 30, "retries": 1, "playlist_items": "1"}) as y:
            i = y.extract_info(url, download=False)
        i = (i.get("entries") or [i])[0] if i else {}
        return "" if i and (i.get("url") or i.get("formats") or i.get("requested_formats")) else "no video came back"
    except (ExtractorError, YoutubeDLError, OSError) as e:
        return " ".join(str(e).split())[:260]


LISTS = {"YouTube playlist": "https://www.youtube.com/playlist?list=PLFgquLnL59alCl_2TQvOiD5Vgm1hCaGSI", "YouTube channel": "https://www.youtube.com/@jawed",
         "SoundCloud set": "https://soundcloud.com/the-concept-band/sets/the-royal-concept-ep"}


def lists():
    """Lists of videos, read the way "Choose videos from this list" does. Only noted: one list may be gone tomorrow."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
    from download import playlist
    for name, url in LISTS.items():
        try:
            r = playlist.read(url, most=30)
            n = [x for x in r["items"] if x["title"] and x["url"].startswith("http")]
            print(f"{'PASS' if n else 'NOTE'} {name}: {len(r['items'])} found, {len(n)} with a title, more: {r['more']}, first: {n[0]['title'][:40] if n else '-'}")
        except (YoutubeDLError, OSError) as e:
            print(f"NOTE {name}: {' '.join(str(e).split())[:200]}")


def main():
    broken = []
    if not sys.argv[1:]:
        lists()
    for name in sys.argv[1:] or SITES:
        errs, ok = [], False
        for u in links(name):
            e = ask(u)
            if not e:
                ok = True
                break
            errs.append(e)
        low = [e.lower() for e in errs]
        real = [e for e, x in zip(errs, low) if not any(k in x for k in DOOR + GONE)]
        if ok:
            print(f"PASS {name}")
        elif not errs:
            print(f"SKIP {name}: no link to test with")
        elif len(real) < 2:
            print(f"NOTE {name}: this computer is turned away, or the test videos are gone ({errs[0]})")
        else:
            broken.append(name)
            print(f"FAIL {name}: {real[0]}")
    print(f"yt-dlp {yt_dlp.version.__version__}. " + (f"Broken: {', '.join(broken)}" if broken else "Nothing is broken."))
    sys.exit(1 if broken else 0)


if __name__ == "__main__":
    main()
