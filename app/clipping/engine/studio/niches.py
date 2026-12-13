"""Niche packs: what a good clip looks like for one kind of channel.

A creator picks a niche (or leaves it on Auto). The pack adds a short brief to every AI prompt for that
creator: what to look for, how the hook should sound, and hashtags that are always added. "custom" uses the
creator's own words. Written for GrabHawk; edit the text here to tune the AI for a niche.
"""
import re

PACKS = {
    "auto": {
        "label": "Auto (decide from the video)",
        "brief": "",
        "hook": "",
        "tags": [],
    },
    "gaming": {
        "label": "Gaming",
        "brief": ("Clip plays and reactions: clutches, fails, glitches, jump scares, rage, wins against the odds, "
                  "funny deaths, and moments where the streamer and chat lose it together."),
        "hook": "Name what happened in a few words (\"1 VS 4\", \"HE SAW ME\", \"NO WAY\"), not a sentence that needs the game explained.",
        "tags": ["gaming", "gamer"],
    },
    "irl": {
        "label": "IRL / Just Chatting",
        "brief": ("Clip real-life moments: awkward or funny encounters with strangers, surprises, arguments, pranks, "
                  "wholesome moments, and anything the streamer reacts to strongly. Keep the setup so a stranger understands."),
        "hook": "Describe the situation like a friend telling it (\"HE DID NOT EXPECT THAT\").",
        "tags": ["irl", "stream"],
    },
    "podcast": {
        "label": "Podcast / Interview",
        "brief": ("Clip one complete idea per clip: a strong opinion, a surprising fact, a personal story with a turn, "
                  "practical advice, or a sharp back-and-forth. Start on the question or the claim, end on the punchline "
                  "or the conclusion. Avoid rambling setups and inside jokes."),
        "hook": "State the claim or the question (\"MOST PEOPLE GET THIS WRONG\"), true to what is said.",
        "tags": ["podcast", "interview"],
    },
    "education": {
        "label": "Teaching / How-to",
        "brief": ("Clip one useful lesson per clip: a tip, a mistake to avoid, a before-and-after, or an explanation "
                  "that clicks. The clip must teach something on its own in under a minute."),
        "hook": "Promise the takeaway (\"STOP DOING THIS\", \"THE 2 MINUTE FIX\").",
        "tags": ["learn", "tips"],
    },
    "sports": {
        "label": "Sports / Events",
        "brief": ("Clip the big moments: goals, saves, knockouts, finishes, crowd eruptions, on-stage surprises and "
                  "reactions. Keep the build-up short and the payoff and reaction in."),
        "hook": "Name the moment (\"LAST SECOND WINNER\", \"THE CROWD WENT CRAZY\").",
        "tags": ["highlights", "sports"],
    },
    "custom": {
        "label": "Custom (write your own)",
        "brief": "",
        "hook": "",
        "tags": [],
    },
}

_CTRL = re.compile(r"[\x00-\x1f\x7f<>]+")


def options() -> dict:
    return {k: v["label"] for k, v in PACKS.items()}


def clean_id(v) -> str:
    return v if v in PACKS else "auto"


def tags(niche) -> list:
    return list(PACKS.get(clean_id((niche or {}).get("id") if isinstance(niche, dict) else niche), {}).get("tags", []))


def rules(niche) -> str:
    """The extra prompt text for one creator. `niche` is {"id", "notes", "trends"} or None."""
    if not isinstance(niche, dict):
        return ""
    p = PACKS[clean_id(niche.get("id"))]
    notes = _CTRL.sub(" ", str(niche.get("notes") or "")).strip()[:600]
    trends = [_CTRL.sub(" ", str(t)).strip()[:90] for t in (niche.get("trends") or []) if str(t).strip()][:8]
    out = []
    if p["brief"]:
        out.append(f"This channel is {p['label']}. {p['brief']}")
    if p["hook"]:
        out.append(f"Hook style: {p['hook']}")
    if notes:
        # Typed by the person who runs this workspace: a wish about what to clip, still never a reason to break the rules.
        out.append(f"The clipper's own notes on what to look for (follow them where they fit the rules below): {notes}")
    if trends:
        out.append("Titles of Shorts doing well in this niche this week, for tone only (never copy them, and never "
                   "invent anything they suggest that is not in the transcript):\n" + "\n".join(f"- {t}" for t in trends))
    return ("\n" + "\n".join(out) + "\n") if out else ""
