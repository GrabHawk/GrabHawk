"""Small helpers for what is safe to show a user."""
import re

_PATH = re.compile(r"(?:[A-Za-z]:)?[\\/][^\s'\"]*[\\/][^\s'\"]+")


def friendly(e, limit=600) -> str:
    """An error message for the user: trimmed, with any server file paths removed. A missing ffmpeg, which Windows
    reports only as "the system cannot find the file specified", is said in plain words with what to do."""
    from . import tools
    if " @ 0x" in str(e):       # FFmpeg's own lines mean nothing to a person; they are in the log
        return tools.explain(e) or "The video program stopped on this one. Try again; if it stops again, the video may be damaged."
    return tools.explain(e) or _PATH.sub("[file]", str(e)[-limit:])

