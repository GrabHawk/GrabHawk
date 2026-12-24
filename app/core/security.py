"""GrabHawk security helpers: strict input validation and safe network access.

Everything the browser UI (or a corrupted settings file) can send to the app passes through
these functions before it is used for files, folders, processes or network requests.
"""
import ipaddress
import os
import re
import socket
import sys
import urllib.parse
import urllib.request

WIN = sys.platform.startswith("win")
ALLOW_PRIVATE = False  # only the automated tests switch this on
MAX_URL = 2048
_CTRL = re.compile(r"[\x00-\x1f\x7f]")
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
HASHTAG_RE = re.compile(r"^#[^\W_]{2,40}$", re.UNICODE)
SAFE_OPEN_EXT = {
    ".mp4", ".mkv", ".webm", ".mov", ".m4v", ".mp3", ".m4a", ".wav", ".opus", ".flac", ".ogg",
    ".jpg", ".jpeg", ".png", ".webp", ".gif", ".srt", ".vtt", ".ass", ".txt",
}


class ValidationError(ValueError):
    """Raised with a message that is safe to show to the user."""


def clean_text(s, limit=200):
    """Strip control characters and cap the length."""
    return _CTRL.sub("", str(s if s is not None else "")).strip()[:limit]


def clean_hashtags(items, limit=15):
    out, seen = [], set()
    for t in (items if isinstance(items, list) else []):
        t = str(t).strip()
        if HASHTAG_RE.match(t) and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
        if len(out) >= limit:
            break
    return out


# ------------------------------------------------------------------ folders
def forbidden_roots(extra=()):
    items = list(extra)
    if WIN:
        for env in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData"):
            v = os.environ.get(env)
            if v:
                items.append(v)
    else:
        items += ["/etc", "/usr", "/bin", "/sbin", "/boot", "/dev", "/proc", "/sys", "/lib", "/lib64",
                  "/System", "/Library", "/private/etc"]
    return [os.path.normcase(os.path.realpath(i)) for i in items if i]


def clean_folder(path, extra_forbidden=()):
    """Return an absolute, safe folder path or raise ValidationError."""
    p = str(path if path is not None else "").strip().strip('"')
    if not p or len(p) > 240 or _CTRL.search(p):
        raise ValidationError("That folder path is not valid.")
    if p.startswith(("\\\\", "//")):
        raise ValidationError("Network paths are not allowed. Choose a folder on this computer.")
    p = os.path.abspath(os.path.expanduser(p))
    real = os.path.realpath(p)  # resolves symlinks and junctions
    if os.path.dirname(real) == real:
        raise ValidationError("Choose a folder, not a whole drive.")
    if any(part.split(".")[0].upper() in _RESERVED for part in real.replace("\\", "/").split("/") if part):
        raise ValidationError("That folder name is reserved by the system.")
    norm = os.path.normcase(real)
    for bad in forbidden_roots(extra_forbidden):
        if norm == bad or norm.startswith(bad.rstrip(os.sep) + os.sep):
            raise ValidationError("GrabHawk will not save into system or program folders. Choose another folder.")
    if os.path.isfile(p):
        raise ValidationError("That path is a file, not a folder.")
    return p


def norm_root(path):
    return os.path.normcase(os.path.realpath(os.path.abspath(str(path))))


def open_allowed(path, roots):
    """Only folders and harmless media or text files inside known download locations may be opened."""
    try:
        if str(path).startswith(("\\\\", "//")) or _CTRL.search(str(path)):
            return False
        p = os.path.realpath(os.path.abspath(str(path)))
    except Exception:
        return False
    n = os.path.normcase(p)
    if not any(n == r or n.startswith(r.rstrip(os.sep) + os.sep) for r in roots):
        return False
    if os.path.isdir(p):
        return True
    return os.path.splitext(p)[1].lower() in SAFE_OPEN_EXT


# ------------------------------------------------------------------ network
def _global(ip):
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global


def host_is_public(host):
    if ALLOW_PRIVATE:
        return True
    host = (host or "").strip("[]").lower().rstrip(".")
    if not host or host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".lan", ".home.arpa")):
        return False
    try:
        return _global(ipaddress.ip_address(host))
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return True  # cannot resolve right now; the request itself will fail
    for info in infos:
        try:
            if not _global(ipaddress.ip_address(info[4][0].split("%")[0])):
                return False
        except ValueError:
            return False
    return True


def clean_url(u):
    u = str(u if u is not None else "").strip()
    if not u or len(u) > MAX_URL or _CTRL.search(u) or re.search(r"\s", u):
        raise ValidationError("That link is not valid.")
    pu = urllib.parse.urlparse(u)
    if pu.scheme not in ("http", "https") or not pu.hostname:
        raise ValidationError("Only http and https links are supported.")
    if pu.username or pu.password:
        raise ValidationError("Links that contain a username or password are not allowed.")
    try:
        pu.port
    except ValueError:
        raise ValidationError("That link is not valid.")
    if not host_is_public(pu.hostname):
        raise ValidationError("Links to this computer or your local network are blocked for safety.")
    return u


_TRACK = re.compile(r"^(si|igsh|igshid|fbclid|gclid|utm_\w+|mibextid|is_from_webapp|sender_device|ref_src|ref_url|feature)$")


def tidy_url(u):
    """The same link without the parts that only say who shared it, so one video pasted twice is one download."""
    pu = urllib.parse.urlparse(u)
    if not pu.query or not re.search(r"(^|\.)(youtube\.com|youtu\.be|instagram\.com|facebook\.com|fb\.watch|tiktok\.com|twitter\.com|x\.com|threads\.net|spotify\.com)$", (pu.hostname or "").lower()):
        return u
    keep = [p for p in pu.query.split("&") if not _TRACK.match(p.split("=", 1)[0].lower())]
    return urllib.parse.urlunparse(pu._replace(query="&".join(keep)))


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        clean_url(newurl)  # every redirect target is checked again
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def safe_fetch(url, max_bytes=2_000_000, timeout=10):
    """Fetch a public http(s) URL with size, time and redirect limits. Returns (bytes, content_type)."""
    clean_url(url)
    opener = urllib.request.build_opener(_SafeRedirect)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with opener.open(req, timeout=timeout) as r:
        ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        data = r.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValidationError("The response was too large.")
    return data, ctype
