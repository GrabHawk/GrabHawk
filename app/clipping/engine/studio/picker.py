"""Finds good moments without an AI: from the words, how they were said and how loud it got.

Used when no AI key is set, or when the AI does not answer (a free key that hit its limit). Every stretch that
begins where a sentence begins and ends where one ends is scored, the way an editor would skim: does the first
sentence make you curious, does something happen in it (a story, a number, a contrast, laughter), does it land?
"""
import re
from collections import Counter

import numpy as np

_W = re.compile(r"[^\W_]+(?:['’][^\W_]+)?", re.U)

# English, Hindi and Urdu in Roman letters, and both scripts: these are the words that open or carry a good moment.
CURIOUS = set("""why how what who when secret truth mistake mistakes problem wrong never nobody everybody everyone always imagine
nobody's actually really worst best biggest hardest first only stop crazy insane weird strange honest honestly believe
kyun kyu kaise kya kab kaun sach sachai galti galat kabhi hamesha koi masla raaz socho sochiye yaqeen asal
क्यों कैसे क्या कब कौन सच गलती गलत कभी हमेशा सोचो सोचिए असल کیوں کیسے کیا کب کون سچ غلطی غلط کبھی ہمیشہ راز سوچو سوچیں اصل""".split())
STORY = set("""remember once suddenly told said asked realized realised happened story day night years ago turned
yaad din raat achanak bola kaha poocha hua qissa kahani saal pehle याद दिन रात अचानक बोला कहा हुआ कहानी साल पहले
یاد دن رات اچانک بولا کہا پوچھا ہوا قصہ کہانی سال پہلے""".split())
FEEL = set("""love hate fear afraid scared angry cry cried laugh laughed died death life money rich poor success fail failed failure
dream happy sad alone panic pain god mother father kids family change changed free lost win won fight
zindagi maut paisa kamyab kamyabi nakaam khwab khushi dukh dard akela maa baap allah khuda dua namaz pyar nafrat dar
ज़िंदगी जिंदगी मौत पैसा कामयाबी सपना खुशी दुख दर्द माँ बाप अल्लाह प्यार डर زندگی موت پیسہ کامیابی خواب خوشی دکھ درد ماں باپ اللہ محبت ڈر""".split())
TURN = set("""but however instead except until because therefore lekin magar phir isliye balke jab tab लेकिन मगर फिर इसलिए बल्कि لیکن مگر پھر اسلیے بلکہ""".split())
LEFTOVER = set("""and so but or because also then anyway well okay ok yeah yes no right um uh like which that's he she they it his her their
aur to toh haan nahi acha phir ya wo woh ye yeh और तो हाँ नहीं अच्छा फिर वो ये اور تو ہاں نہیں اچھا پھر وہ یہ""".split())
DULL = re.compile(r"(?i)\b(subscribe|like and share|bell icon|sponsor|sponsored|discount code|promo code|link in (?:the )?(?:bio|description)|"
                  r"welcome (?:back )?to|thank you (?:very much|so much|all)|thanks for watching|today's (?:video|episode)|in this video|see you)\b")
STOP = set("""the a an and or but so to of in on at for with from by as is are was were be been it its this that these those i you he she we they
me my your his her our their them us do does did not no yes just very really can could will would should have has had there here what which who when
where why how if than then about into out up down all some any more most like know think going get got one two because over also well thing things
people time way make say said see want look right okay yeah oh um uh gonna i'm it's that's don't you're they're we're didn't i've can't he's she's
hai hain ka ki ke ko se me mein ye yeh wo woh aur ek bhi nahi to toh jo ho tha thi kar kya main hum aap unhe unka uske iska par per hi na ga gi ge raha rahi rahe""".split())


def _tok(text):
    return [t.lower() for t in _W.findall(text)]


def _sentences(words, ends):
    """The transcript as sentences: [{"s", "e", "text", "tok"}]. A very long one is split at its longest pause."""
    stop, out, cur = set(ends), [], []

    def add(ws):
        if ws and ws[-1]["e"] - ws[0]["s"] > 16 and len(ws) > 12:
            gaps = [ws[i + 1]["s"] - ws[i]["e"] for i in range(3, len(ws) - 4)]
            k = 4 + int(np.argmax(gaps))
            add(ws[:k])
            add(ws[k:])
        elif ws:
            t = " ".join(w["w"] for w in ws)
            out.append({"s": ws[0]["s"], "e": ws[-1]["e"], "text": t, "tok": _tok(t)})
    for w in words:
        cur.append(w)
        if w["e"] in stop:
            add(cur)
            cur = []
    add(cur)
    return [x for x in out if x["tok"]]


def _opening(s):
    """How well a sentence works as the first thing a stranger hears."""
    t = s["tok"]
    v = 0.0
    if t[0] in LEFTOVER:
        v -= 1.1 if len(t) > 1 and t[1] not in CURIOUS else 0.4
    if "?" in s["text"] or "؟" in s["text"]:
        v += 1.3
    first = t[:14]
    v += min(1.5, 0.6 * sum(w in CURIOUS for w in first)) + (0.5 if any(w in STORY for w in first) else 0)
    v += 0.4 if any(w in ("you", "your", "aap", "tum", "आप", "तुम", "آپ", "تم") for w in first) else 0
    v += 0.4 if any(any(ch.isdigit() for ch in w) for w in first) else 0
    v += 0.3 if t[0] in ("i", "my", "we", "main", "mera", "मैं", "میں") else 0
    if len(t) < 3:
        v -= 0.7
    return v


def _cut(text, limit):
    text = text.strip().rstrip(",;:-")
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",;:- ") + "…"


def _hook(sents):
    """The line that goes big on the video: a short sentence that was really said, a question or a claim first."""
    best, top = "", -9.0
    for i, s in enumerate(sents):
        raw = [w for w in re.sub(r"[\"“”]", "", s["text"]).split() if w]
        while raw and _tok(raw[0]) and _tok(raw[0])[0] in LEFTOVER and len(raw) > 3:
            raw = raw[1:]
        if not 2 <= len(raw) <= 7:
            continue
        t = _tok(" ".join(raw))
        v = sum(w in CURIOUS for w in t) + sum(w in FEEL for w in t) + (1.0 if raw[-1][-1:] in "?؟" else 0) - i * 0.08 - (0.8 if len(raw) < 3 else 0)
        if v > top:
            best, top = " ".join(raw), v
    if top < 0.9:
        raw = [w for w in sents[0]["text"].split()]
        while len(raw) > 4 and _tok(raw[0]) and _tok(raw[0])[0] in LEFTOVER:
            raw = raw[1:]
        more, raw = len(raw) > 6, raw[:6]
        while more and len(raw) > 4 and (_tok(raw[-1]) or [""])[0] in STOP | TURN | {"in", "to", "that", "his"}:
            raw = raw[:-1]                          # "WE PLEDGE OUR BEST EFFORTS…", not "… EFFORTS TO…"
        best = " ".join(raw).rstrip(",;:") + ("…" if more else "")
    return best.strip(" .,;:")


def pick(words, z, ends, n, min_len, max_len, duration):
    """Up to n moments, best first, in the same shape the AI answers in. z: loudness for each second (0 = usual)."""
    sents = _sentences(words, ends)
    if not sents:
        return []
    z = np.asarray(z, dtype=float)
    count = Counter(t for s in sents for t in set(s["tok"]) if t not in STOP and len(t) > 3)
    topics = [w for w, c in count.most_common(14) if c >= 2]
    ideal = min(max_len * 0.8, max(min_len * 1.3, 34))
    pace = len(words) / max(1.0, sum(s["e"] - s["s"] for s in sents))

    def loud(a, b):
        seg = z[int(max(0, a)):int(max(0, b)) + 1]
        return float(seg.max()) if len(seg) else 0.0
    cands = []
    for i, a in enumerate(sents):
        open_ = _opening(a)
        for j in range(i, len(sents)):
            b = sents[j]
            dur = b["e"] - a["s"]
            if dur > max_len:
                break
            if dur < min_len:
                continue
            part = sents[i:j + 1]
            tok = [t for s in part for t in s["tok"]]
            text = " ".join(s["text"] for s in part)
            gap = (sents[j + 1]["s"] - b["e"]) if j + 1 < len(sents) else 1.0
            per = 30.0 / dur
            v = 1.2 * open_
            v += min(1.6, 0.35 * per * sum(t in FEEL for t in tok)) + min(1.2, 0.3 * per * sum(t in STORY for t in tok))
            v += min(0.8, 0.2 * per * sum(t in TURN for t in tok)) + min(0.9, 0.12 * per * sum(t in topics for t in tok))
            v += min(0.8, 0.4 * sum(any(c.isdigit() for c in t) for t in tok))
            v += 0.45 * min(3.0, max(0.0, loud(a["s"], b["e"]) - 0.8)) + 0.45 * min(2.0, max(0.0, loud(b["e"] - 1, b["e"] + 2) - 0.6))   # laughter or applause
            v += 0.6 * min(1.0, max(0.0, gap - 0.3)) + (0.3 if b["text"][-1:] in ".!?؟।" else 0)                 # it lands, then a pause
            v += 0.5 * min(1.3, len(tok) / dur / pace) - 0.7 * abs(dur - ideal) / ideal
            v -= 1.8 * len(DULL.findall(text)) + (0.8 if a["s"] < duration * 0.02 else 0) + (0.6 if b["e"] > duration * 0.985 else 0)
            quiet = max([y["s"] - x["e"] for x, y in zip(part, part[1:])] or [0])
            v -= 0.5 * max(0.0, quiet - 2.5)                                                                       # music, a film, nothing said
            v -= 0.8 * max(0.0, _opening(b)) if j > i else 0                                                      # it stops where the next story starts
            v -= 0.9 if b["tok"][-1] in TURN | {"and", "the", "a", "to", "of"} else 0
            cands.append((v, i, j))
    cands.sort(reverse=True)
    out, used = [], []
    top = cands[0][0] if cands else 1.0
    for v, i, j in cands:
        s, e = sents[i]["s"], sents[j]["e"]
        if any(min(e, y) - max(s, x) > 0.1 * (e - s) for x, y in used):
            continue
        used.append((s, e))
        part = sents[i:j + 1]
        c = Counter(t for p in part for t in p["tok"] if t not in STOP and len(t) > 3)
        tok = {t for p in part for t in p["tok"]}
        strong = [w for w, _k in c.most_common(12) if w in FEEL or w in CURIOUS or w in topics][:6] or [w for w, _k in c.most_common(4)]
        title = _cut(re.sub(r"\s+", " ", next((p["text"] for p in part[:3] if _opening(p) > 0.5), part[0]["text"])), 70)
        out.append({"start": s, "end": e, "exact": True, "score": int(round(max(45, min(88, 80 - 5 * (top - v) + min(4, max(-8, top - 5)))))),
                    "category": "story" if len(tok & STORY) >= 3 else "take" if len(tok & FEEL) >= 2 else "other",
                    "hook": _hook(part), "title": title[:1].upper() + title[1:], "description": _cut(" ".join(p["text"] for p in part[:2]), 180),
                    "hashtags": [w for w in topics if w in c][:3] + ["shorts"], "highlight_words": strong,
                    "reason": "A clear start, " + ("a strong reaction and " if loud(s, e) > 1.8 else "") + "a finished thought. Picked by GrabHawk itself, without AI."})
        if len(out) >= n:
            break
    return out
