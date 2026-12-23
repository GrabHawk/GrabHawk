"""Follow the speaker: where the tall picture has to look so the person talking stays in it.

A 16:9 video cut to 9:16 keeps only a third of its width. This finds the faces, works out who is talking and gives
the left edge of that third for every frame of the clip:

- inside one camera shot the picture stands still, unless the person really walks (no nervous wobble);
- at a cut in the video it jumps with the cut, exactly on that frame;
- with several people it shows the one whose mouth moves, or all of them when they fit;
- a shot without a face (a slide, a map, a wide view) is shown whole, on a blurred background.

The faces are found by YuNet (Shiqi Yu, MIT licence, see face.LICENSE.txt), a very small network that runs here in
plain numpy: nothing to install, nothing leaves the computer.
"""
import subprocess
from pathlib import Path

import numpy as np

from . import config
from .media import NO_WINDOW

EVERY = 7            # faces are looked for on every 7th frame of the 30 a second
LOOK_W = 640         # and on a picture this wide
SMALL = (48, 27)     # cuts are found on a much smaller one
MIN_SCORE = 0.6
ENOUGH = 0.4         # below this part of the clip with a face, the clip keeps the whole picture


# ------------------------------------------------------------------ the network
class _Net:
    def __init__(self):
        z = np.load(Path(__file__).with_name("face.npz"))
        self.w = [(z[f"w{i}"].astype(np.float32), z[f"b{i}"].astype(np.float32)) for i in range(53)]

    def _conv(self, x, i, stride=1):
        w, b = self.w[i]
        n, c, h, wd = x.shape
        if w.shape[2] == 1:                                        # 1x1: a matrix product
            y = np.matmul(w[:, :, 0, 0], x.reshape(n, c, -1)).reshape(n, -1, h, wd)
        else:
            p = np.pad(x, ((0, 0), (0, 0), (1, 1), (1, 1)))
            y = None
            for r in range(3):
                for k in range(3):
                    s = p[:, :, r:r + h:stride, k:k + wd:stride]
                    if w.shape[1] == 1 and w.shape[0] == c:        # one filter for each channel
                        t = s * w[:, 0, r, k][None, :, None, None]
                    else:
                        t = np.matmul(w[:, :, r, k], s.reshape(n, c, -1)).reshape(n, -1, s.shape[2], s.shape[3])
                    y = t if y is None else np.add(y, t, out=y)
        return y + b[None, :, None, None]

    def _two(self, x, i):                                          # 1x1, then a filter for each channel, then relu
        return np.maximum(self._conv(self._conv(x, i), i + 1), 0)

    @staticmethod
    def _pool(x):
        return np.maximum(np.maximum(x[:, :, ::2, ::2], x[:, :, 1::2, ::2]), np.maximum(x[:, :, ::2, 1::2], x[:, :, 1::2, 1::2]))

    def __call__(self, x):
        """x: pictures as float32 (n, 3, h, w), blue-green-red, 0 to 255, sides a multiple of 32."""
        x = self._pool(self._two(np.maximum(self._conv(x, 0, 2), 0), 1))
        x = self._two(self._two(self._two(self._two(x, 3), 5), 7), 9)
        f8 = self._two(self._two(self._pool(x), 11), 13)
        f16 = self._two(self._two(self._pool(f8), 15), 17)
        f32 = self._two(self._two(self._pool(f16), 19), 21)

        def up(a):
            return a.repeat(2, axis=2).repeat(2, axis=3)
        p32 = self._two(f32, 23)
        p16 = self._two(f16 + up(p32), 25)
        p8 = self._two(f8 + up(p16), 27)
        out = []
        for j, (p, s) in enumerate(((p8, 8), (p16, 16), (p32, 32))):
            cls, box, obj, kps = (self._conv(self._conv(p, 29 + part * 6 + j * 2), 30 + part * 6 + j * 2) for part in range(4))
            out.append((s, cls, box, obj, kps))
        return out


_net = None


def faces(batch, min_score=MIN_SCORE):
    """For each picture (uint8, n x h x w x 3, blue-green-red): a list of (x, y, w, h, score, the five points)."""
    global _net
    if _net is None:
        _net = _Net()
    n, h, w, _ = batch.shape
    ph, pw = -h % 32, -w % 32
    x = np.pad(batch, ((0, 0), (0, ph), (0, pw), (0, 0))).transpose(0, 3, 1, 2).astype(np.float32)
    found = [[] for _ in range(n)]
    for s, cls, box, obj, kps in _net(x):
        score = np.sqrt(1 / (1 + np.exp(-np.clip(cls[:, 0], -30, 30))) / (1 + np.exp(-np.clip(obj[:, 0], -30, 30))))
        for i, r, c in zip(*np.nonzero(score > min_score)):
            b, k = box[i, :, r, c], kps[i, :, r, c].reshape(5, 2)
            cx, cy = (c + b[0]) * s, (r + b[1]) * s
            fw, fh = float(np.exp(min(b[2], 6)) * s), float(np.exp(min(b[3], 6)) * s)
            found[i].append((float(cx - fw / 2), float(cy - fh / 2), fw, fh, float(score[i, r, c]), (k + (c, r)) * s))
    return [_best(f) for f in found]


def _iou(a, b):
    ix = max(0.0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    return ix * iy / (a[2] * a[3] + b[2] * b[3] - ix * iy + 1e-6)


def _best(found):
    keep = []
    for f in sorted(found, key=lambda f: -f[4]):
        if all(_iou(f, k) < 0.3 for k in keep):
            keep.append(f)
    return keep[:12]


# ------------------------------------------------------------------ reading the clip
def _read(src, start, dur, vf, size, channels):
    """The clip's frames through one ffmpeg filter, in pieces, so a long clip does not fill the memory."""
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-ss", f"{start:.2f}", "-t", f"{dur:.2f}", "-i", str(src), "-an", "-sn", "-filter:v",
                          f"fps={config.OUT_FPS},{vf}", "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt",
                          "bgr24" if channels == 3 else "gray", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
    w, h = size
    one = w * h * channels
    try:
        while True:
            b = p.stdout.read(one * 16)
            n = len(b) // one
            if not n:
                break
            yield np.frombuffer(b[:n * one], np.uint8).reshape((n, h, w, channels) if channels == 3 else (n, h, w))
    finally:
        p.stdout.close()
        if p.poll() is None:
            p.kill()
        p.wait()


def cuts(small):
    """The frames where another shot begins."""
    if len(small) < 3:
        return []
    f = small.astype(np.int16)
    d = np.abs(np.diff(f, axis=0)).mean(axis=(1, 2))
    out = []
    for i in range(len(d)):
        near = np.concatenate([d[max(0, i - 12):i], d[i + 1:i + 13]])
        if d[i] > 11 and d[i] > 3.2 * (np.median(near) + 0.8) and d[i] >= near.max() * 0.999 and (not out or i + 1 - out[-1] >= 6):
            out.append(i + 1)
    return out


def _patch(img, cx, cy, w, h):
    """A small grey copy of one spot, evened out in brightness, to compare with the next one."""
    x0, x1, y0, y1 = int(cx - w / 2), int(cx + w / 2), int(cy - h / 2), int(cy + h / 2)
    H, W = img.shape[:2]
    if x0 < 0 or y0 < 0 or x1 > W or y1 > H or x1 - x0 < 5 or y1 - y0 < 3:
        return None
    g = img[y0:y1, x0:x1].mean(axis=2)
    g = g[np.linspace(0, g.shape[0] - 1, 10).astype(int)][:, np.linspace(0, g.shape[1] - 1, 16).astype(int)]
    return (g - g.mean()) / (g.std() + 6)


def _looks(img, f):
    """The mouth and the eyes of a face, as two small pictures: the mouth moves when that person talks."""
    k, w = f[5], f[2]
    eyes, mouth = (k[0] + k[1]) / 2, (k[3] + k[4]) / 2
    return _patch(img, mouth[0], mouth[1], w * 0.6, w * 0.4), _patch(img, eyes[0], eyes[1], w * 0.8, w * 0.35)


class _Person:
    """One face, followed through one shot."""
    def __init__(self, i, f, look):
        self.at, self.f, self.talk, self.look = [i], [f], [0.0], look

    def add(self, i, f, look):
        m0, e0 = self.look
        m1, e1 = look
        move = 0.0
        if m0 is not None and m1 is not None:
            move = float(np.abs(m1 - m0).mean())
            if e0 is not None and e1 is not None:
                move = max(0.0, move - 0.6 * float(np.abs(e1 - e0).mean()))
        self.at.append(i)
        self.f.append(f)
        self.talk.append(move)
        self.look = look

    height = property(lambda s: float(np.median([f[3] for f in s.f])))
    middle = property(lambda s: float(np.median([f[0] + f[2] / 2 for f in s.f])))


def _people(seen):
    """The faces of one shot, joined from picture to picture. seen: [(frame, picture, faces)]."""
    people = []
    for i, img, found in seen:
        free = list(people)
        for f in found:
            cx, cy = f[0] + f[2] / 2, f[1] + f[3] / 2
            best, far = None, 1.1
            for p in free:
                g = p.f[-1]
                size = max(g[2], f[2])
                d = float(np.hypot(cx - g[0] - g[2] / 2, cy - g[1] - g[3] / 2)) / (size + 1e-6)
                d /= 1 + 0.35 * ((i - p.at[-1]) / EVERY - 1)
                if d < far and 0.5 < f[2] / g[2] < 2 and i - p.at[-1] <= EVERY * 12:
                    best, far = p, d
            look = _looks(img, f)
            if best:
                best.add(i, f, look)
                free.remove(best)
            else:
                people.append(_Person(i, f, look))
    enough = max(1, len(seen) * 0.25)
    people = [p for p in people if len(p.at) >= enough]
    tallest = max((p.height for p in people), default=0)
    return [p for p in people if p.height >= tallest * 0.45]     # people far behind do not count


def _smooth(v, sigma):
    if len(v) < 3 or sigma < 0.5:
        return v
    r = int(min(len(v) - 1, sigma * 3))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    return np.convolve(np.pad(v, r, mode="edge"), k / k.sum(), mode="valid")


def _walk(p, a, b, wide):
    """The middle of the picture for frames a to b while looking at person p. wide: the width that is shown."""
    at, x = np.array(p.at), np.array([f[0] + f[2] / 2 for f in p.f])
    if len(x) >= 5:
        x = np.array([np.median(x[max(0, i - 1):i + 2]) for i in range(len(x))])     # one wrong face does not pull it away
    inside = (at >= a) & (at < b)
    if inside.any():
        at, x = at[inside], x[inside]
    if x.max() - x.min() < 0.26 * wide:
        return np.full(b - a, float(np.median(x)))               # sitting or standing: the picture does not move
    path = np.interp(np.arange(a, b), at, x)
    # A walking person: the camera follows once they leave the middle, slowly, like a hand on a tripod.
    slack, cam, out = 0.09 * wide, float(np.median(x[:3])), np.empty(b - a)
    for i, t in enumerate(path):
        cam += max(0.0, t - cam - slack) + min(0.0, t - cam + slack)
        out[i] = cam
    return _smooth(out, 0.45 * config.OUT_FPS)


def _turns(people, a, b):
    """Who is talking when, in a shot with several people who do not fit together: [(from, to, person)]."""
    step = np.arange(a, b, EVERY)
    if len(step) < 2:
        return [(a, b, max(people, key=lambda p: p.height))]
    levels = []
    for p in people:
        v = np.interp(step, p.at, p.talk)
        gone = np.array([min(abs(np.array(p.at) - s)) > EVERY * 6 for s in step])
        near = (p.height / max(q.height for q in people)) ** 0.7           # someone further back has to talk clearly more
        levels.append(np.where(gone, 0.0, _smooth(v, 3.5)) * near)
    lv = np.array(levels)
    now = int(np.argmax(lv[:, :max(4, len(step) // 4)].mean(axis=1)))
    turns, since, begin = [], None, a
    for i, s in enumerate(step):
        top = int(np.argmax(lv[:, i]))
        if top != now and lv[top, i] > 1.35 * lv[now, i] + 0.02:
            since = s if since is None else since
            if s - since >= 0.8 * config.OUT_FPS and since - begin >= 2.0 * config.OUT_FPS and b - since >= 1.2 * config.OUT_FPS:
                cut = int(since) - 12                              # the evening-out of the numbers notices it a little late
                turns.append((begin, cut, people[now]))
                now, begin, since = top, cut, None
        else:
            since = None
    turns.append((begin, b, people[now]))
    return turns


# ------------------------------------------------------------------ the plan
def plan(src, start, end, src_w, src_h, duo=False):
    """{"x": the left edge for every frame (parts of the picture's width), "full": [[from, to]] the frames shown whole},
    or None when there is nobody to follow."""
    if src_h >= src_w or end - start < 0.5:
        return None
    dur = end - start
    small = [f for f in _read(src, start, dur, f"scale={SMALL[0]}:{SMALL[1]}:flags=area", SMALL, 1)]
    if not small:
        return None
    small = np.concatenate(small)
    n = len(small)
    lh = max(2, int(round(LOOK_W * src_h / src_w / 2)) * 2)
    seen, i = [], 0
    for part in _read(src, start, dur, f"select=not(mod(n\\,{EVERY})),scale={LOOK_W}:{lh}", (LOOK_W, lh), 3):
        for k in range(0, len(part), 4):
            for img, f in zip(part[k:k + 4], faces(part[k:k + 4])):
                seen.append((i * EVERY, img, f))
                i += 1
    return _plan(small, seen, n, src_w, src_h, lh, duo)


def _plan(small, seen, n, src_w, src_h, lh, duo=False):
    wide = LOOK_W * (src_h * 9 / 16) / src_w                       # what the tall picture shows, on the 640 wide copy
    marks = [0] + cuts(small) + [n]
    x, full, shots, pairs = np.full(n, LOOK_W / 2.0), [], [], []
    for a, b in zip(marks, marks[1:]):
        here = [s for s in seen if a <= s[0] < b]
        people = _people(here)
        if not here and shots:                                     # a shot shorter than a blink: stay as it was
            x[a:b] = x[a - 1]
            if full and full[-1][1] == a:
                full[-1][1] = b
            continue
        if not people:
            full.append([a, b]) if not (full and full[-1][1] == a) else full[-1].__setitem__(1, b)
            shots.append((a, b, None))
            continue
        lo = min(p.middle - p.f[0][2] / 2 for p in people)
        hi = max(p.middle + p.f[0][2] / 2 for p in people)
        if duo and len(people) > 1 and b - a >= config.OUT_FPS:
            pairs.append((a, b, sorted(sorted(people, key=lambda p: -p.height * len(p.at))[:2], key=lambda p: p.middle)))
        if len(people) > 1 and hi - lo <= wide * 0.92:
            x[a:b] = (lo + hi) / 2
        elif len(people) > 1:
            for c, d, p in _turns(people, a, b):
                x[c:d] = _walk(p, c, d, wide)
        else:
            x[a:b] = _walk(people[0], a, b, wide)
        shots.append((a, b, people))
    with_face = sum(b - a for a, b, p in shots if p)
    if with_face < ENOUGH * n:
        return None
    if _webcam(shots, lh):
        return None
    left = np.clip((x - wide / 2) / LOOK_W, 0.0, max(0.0, 1 - wide / LOOK_W))
    return {"x": [round(float(v), 4) for v in left], "full": [[int(a), int(b)] for a, b in full],
            "duo": _halves(pairs, lh) if pairs else None}


def _halves(pairs, lh):
    """Two people, one above the other: the part of the picture (9 wide, 8 high) each half shows, for every shot with two of them.
    All halves of a clip are the same size, so nobody is suddenly nearer. Numbers are parts of the picture's width and height."""
    tall = float(np.median([p.height for _a, _b, two in pairs for p in two]))
    h = min(float(lh), LOOK_W * 8 / 9, max(lh * 0.45, tall * 3.1))
    w = h * 9 / 8
    shots = []
    for a, b, two in pairs:
        spots = []
        for p in two:
            mid = float(np.median([f[1] + f[3] / 2 for f in p.f]))
            spots += [round(min(max(0.0, p.middle - w / 2), LOOK_W - w) / LOOK_W, 4), round(min(max(0.0, mid - h * 0.44), lh - h) / lh, 4)]
        shots.append([int(a), int(b)] + spots)
    return {"w": round(w / LOOK_W, 4), "h": round(h / lh, 4), "shots": shots}


def _webcam(shots, lh):
    """A small face that sits still at the side of the picture all the time is a streamer's webcam over a game or a
    screen: what matters there is the rest of the picture."""
    ps = [p for _a, _b, people in shots for p in people or []]
    if not ps:
        return False
    mids = np.array([f[0] + f[2] / 2 for p in ps for f in p.f]) / LOOK_W
    m = float(np.median(mids))
    return (m < 0.24 or m > 0.76) and float(np.abs(mids - m).max()) < 0.06 and float(np.median([p.height for p in ps])) < 0.24 * lh


def duo_commands(duo, src_w, src_h, fps):
    """Where the two halves look, shot by shot."""
    out = []
    for a, _b, x1, y1, x2, y2 in duo["shots"]:
        t = max(0.0, (a - 0.5) / fps)
        out.append(f"{t:.4f} crop@up x {int(x1 * src_w)}, crop@up y {int(y1 * src_h)}, crop@low x {int(x2 * src_w)}, crop@low y {int(y2 * src_h)};")
    return "\n".join(out) + "\n"


def commands(xs, width, fps):
    """The moves for ffmpeg's crop step: one line for each frame where the left edge changes."""
    out, last = [], None
    for i, v in enumerate(xs):
        px = int(round(v * width / 2)) * 2
        if px != last:
            out.append(f"{max(0.0, (i - 0.5) / fps):.4f} crop@cam x {px};")
            last = px
    return "\n".join(out) + "\n"
