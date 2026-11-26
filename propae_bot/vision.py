"""Screen reading for Propae Pummel: the round board, the Propaes on it, the hammer ring
and the Play Again / Quit buttons.

Every function takes a BGRA (mss) or BGR screenshot of the Roblox client area as a numpy
array and works at any window size: sizes are measured relative to the board.
Colours were sampled from a 1920x1080 recording (see HANDOFF.md / README).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# ----------------------------------------------------------------------------- kinds
# name -> points. Values from the wiki + the score pop-ups in the recording.
VALUES = {
    "brown": 100,     # brown body, orange beak (most common)
    "lavender": 250,  # pale pink-purple body
    "gold": 500,      # bright yellow (the wiki says gold pays 200-1000)
    "lightblue": 750, # pale blue body, blue beak
    "indigo": -200,   # dark blue-violet body: NEVER hit this one
    "king": 2000,     # crowned brown one in the centre; makes the hammer huge
}


@dataclass
class Board:
    """The black play floor, as an ellipse in client-area pixels."""
    cx: float
    cy: float
    ax: float  # half width
    ay: float  # half height

    def norm(self, x, y):
        """0 at the centre, 1 on the rim."""
        return np.hypot((np.asarray(x) - self.cx) / self.ax, (np.asarray(y) - self.cy) / self.ay)

    @property
    def bbox(self) -> tuple[int, int, int, int]:
        return (int(self.cx - self.ax), int(self.cy - self.ay),
                int(2 * self.ax), int(2 * self.ay))


@dataclass
class Propae:
    x: float        # aim point (client px): lower body, close to where it stands
    y: float
    kind: str
    area: float     # body area in client px^2
    top: float
    bottom: float
    left: float
    right: float

    @property
    def value(self) -> int:
        return VALUES[self.kind]


@dataclass
class Ring:
    """The green hammer ring. It sits where the mouse points on the floor."""
    x: float
    y: float
    rx: float  # half width
    ry: float


# ----------------------------------------------------------------------------- helpers
def _bgr(img: np.ndarray) -> np.ndarray:
    return img[..., :3]


def hsv(img: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """OpenCV-style HSV (H 0-180, S 0-255, V 0-255) with numpy only."""
    a = _bgr(img).astype(np.int32)
    b, g, r = a[..., 0], a[..., 1], a[..., 2]
    v = np.maximum(np.maximum(b, g), r)
    mn = np.minimum(np.minimum(b, g), r)
    d = v - mn
    s = np.where(v > 0, d * 255 // np.maximum(v, 1), 0)
    dd = np.maximum(d, 1).astype(np.float32)
    h = np.where(v == r, (g - b) / dd * 30.0,
                 np.where(v == g, 60.0 + (b - r) / dd * 30.0, 120.0 + (r - g) / dd * 30.0))
    h = np.where(d == 0, 0.0, h)
    h = np.mod(h, 180.0)
    return h.astype(np.int16), s.astype(np.int16), v


def label(mask: np.ndarray) -> list[np.ndarray]:
    """4-connected components of a boolean mask. Returns a list of (N,2) [y,x] arrays.
    Works on horizontal runs with union-find, so the Python loop is per run, not per pixel."""
    h, w = mask.shape
    pad = np.zeros((h, w + 2), np.int8)
    pad[:, 1:-1] = mask
    d = np.diff(pad, axis=1)
    sy, sx = np.nonzero(d == 1)    # run starts (x in mask coords)
    _, ex = np.nonzero(d == -1)    # run ends (exclusive); same order as starts
    n = len(sy)
    if n == 0:
        return []
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    rs = np.searchsorted(sy, np.arange(h + 1)).tolist()
    sxl, exl = sx.tolist(), ex.tolist()
    for y in range(1, h):
        a0, a1, b0, b1 = rs[y - 1], rs[y], rs[y], rs[y + 1]
        if a0 == a1 or b0 == b1:
            continue
        i, j = a0, b0
        while i < a1 and j < b1:
            if sxl[i] < exl[j] and sxl[j] < exl[i]:  # overlap
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[rj] = ri
            if exl[i] < exl[j]:
                i += 1
            else:
                j += 1
    roots = np.array([find(i) for i in range(n)])
    lens = ex - sx
    order = np.argsort(roots, kind="stable")
    roots_s = roots[order]
    cuts = np.nonzero(np.diff(roots_s))[0] + 1
    out = []
    for grp in np.split(order, cuts):
        L = lens[grp]
        ys = np.repeat(sy[grp], L)
        starts = np.repeat(sx[grp], L)
        offs = np.arange(L.sum()) - np.repeat(np.cumsum(L) - L, L)
        out.append(np.stack([ys, starts + offs], axis=1))
    return out


# ----------------------------------------------------------------------------- board
def find_board(img: np.ndarray) -> Board | None:
    """Find the glowing cyan rim of the game floor. In the arcade (not playing) the two
    machines are small, so requiring a wide rim also tells us a game view is open."""
    H, W = img.shape[:2]
    step = 4
    a = _bgr(img)[::step, ::step].astype(np.int16)
    b, g, r = a[..., 0], a[..., 1], a[..., 2]
    cyan = (b > 190) & (g > 140) & (r < 160) & (b - r > 70)
    best = None
    for comp in label(cyan):
        if len(comp) < 60:
            continue
        y0, x0 = comp.min(0)
        y1, x1 = comp.max(0)
        w, h = (x1 - x0 + 1) * step, (y1 - y0 + 1) * step
        if w < 0.30 * W or h < 0.25 * H:
            continue
        if not 1.15 < w / h < 2.0:
            continue
        # a ring, not a filled shape
        if len(comp) * step * step > 0.35 * w * h:
            continue
        if best is None or w > best[2]:
            best = (x0 * step, y0 * step, w, h)
    if best is None:
        return None
    x, y, w, h = best
    # The rim is ~4% of the half width thick; the floor is inside it.
    return Board(cx=x + w / 2, cy=y + h / 2, ax=w / 2 * 0.955, ay=h / 2 * 0.94)


# ----------------------------------------------------------------------------- pixels
STEP = 2  # analyse every 2nd pixel of the board: plenty for ~60 px wide Propaes

# class ids in the label map
NONE, BROWN, LAVENDER, LIGHTBLUE, INDIGO, GOLD = range(6)
CLASS_NAMES = {BROWN: "brown", LAVENDER: "lavender", LIGHTBLUE: "lightblue",
               INDIGO: "indigo", GOLD: "gold"}


def classify(crop: np.ndarray, keep: np.ndarray | None = None) -> np.ndarray:
    """Per-pixel Propae body class. Pop-up score text, POW bursts, smoke and the hammer
    are excluded by saturation/brightness: the bodies are muted, the effects are not.
    Only pixels in `keep` that are brighter than the floor are examined (fast path)."""
    a = _bgr(crop)
    v_all = np.maximum(np.maximum(a[..., 0], a[..., 1]), a[..., 2])
    cand = v_all >= 36
    if keep is not None:
        cand &= keep
    cls = np.zeros(cand.shape, np.uint8)
    idx = np.nonzero(cand)
    if len(idx[0]) == 0:
        return cls
    h, s, v = hsv(a[idx])
    c = np.zeros(h.shape, np.uint8)
    c[(h >= 4) & (h <= 21) & (s >= 38) & (s <= 130) & (v >= 70) & (v <= 165)] = BROWN
    c[(h >= 132) & (h <= 168) & (s >= 35) & (s <= 120) & (v >= 95) & (v <= 200)] = LAVENDER
    c[(h >= 90) & (h <= 110) & (s >= 35) & (s <= 125) & (v >= 150)] = LIGHTBLUE
    c[(h >= 108) & (h <= 132) & (s >= 95) & (v >= 36) & (v <= 125)] = INDIGO
    c[(h >= 21) & (h <= 35) & (s >= 170) & (v >= 200)] = GOLD
    cls[idx] = c
    return cls


_mask_cache: dict = {}


def _floor_mask(board: Board, shape, x0: int, top: int) -> np.ndarray:
    """Pixels whose foot (a bit lower on screen) is on the floor. Cached per board."""
    key = (round(board.cx), round(board.cy), round(board.ax), round(board.ay), shape, x0, top)
    m = _mask_cache.get(key)
    if m is None:
        yy, xx = np.mgrid[0:shape[0], 0:shape[1]]
        X = x0 + xx * STEP
        Y = top + yy * STEP
        m = board.norm(X, Y + 0.05 * 2 * board.ay) < 1.0
        _mask_cache.clear()
        _mask_cache[key] = m
    return m


def find_propaes(img: np.ndarray, board: Board, min_size: float = 0.022) -> list[Propae]:
    """All Propaes standing on the floor, with an aim point and a kind."""
    bx, by, bw, bh = board.bbox
    H, W = img.shape[:2]
    # include a margin above the board: Propaes at the back stick out over the rim
    top = max(0, int(by - 0.15 * bh))
    x0, x1 = max(0, bx), min(W, bx + bw)
    y1 = min(H, by + bh)
    crop = img[top:y1:STEP, x0:x1:STEP]
    cls = classify(crop, _floor_mask(board, crop.shape[:2], x0, top))

    min_px = (min_size * 2 * board.ax / STEP) ** 2
    out: list[Propae] = []
    for cid, name in CLASS_NAMES.items():
        m = cls == cid
        if m.sum() < min_px:
            continue
        # close 1-cell gaps (texture, beak, text over the body) before grouping
        g = m.copy()
        g[1:] |= m[:-1]
        g[:-1] |= m[1:]
        g[:, 1:] |= m[:, :-1]
        g[:, :-1] |= m[:, 1:]
        for comp in label(g):
            if len(comp) < min_px:
                continue
            real = m[comp[:, 0], comp[:, 1]]
            n = int(real.sum())
            if n < min_px:
                continue
            ys = comp[real, 0]
            xs = comp[real, 1]
            t, b_ = ys.min(), ys.max()
            l, r = xs.min(), xs.max()
            bw_, bh_ = r - l + 1, b_ - t + 1
            fill = n / (bw_ * bh_)
            if fill < 0.25:  # stringy = effects/text, not a body
                continue
            if cid == GOLD and fill < 0.45:  # POW! letters have dark outlines inside
                continue
            if bw_ > 2.3 * bh_:          # wide and flat = a slice of POW! lettering
                continue
            cx = xs.mean()
            ay_ = b_ - 0.30 * bh_
            out.append(Propae(x=x0 + cx * STEP, y=top + ay_ * STEP, kind=name,
                              area=n * STEP * STEP, top=top + t * STEP,
                              bottom=top + b_ * STEP, left=x0 + l * STEP,
                              right=x0 + r * STEP))
    out = _merge(out, gap=0.045 * board.ax)
    _mark_king(img, board, out)
    return out


def _merge(ps: list[Propae], gap: float) -> list[Propae]:
    """Join pieces of one body split by the hammer handle, a beak or pop-up text."""
    ps = sorted(ps, key=lambda p: -p.area)
    done: list[Propae] = []
    for p in ps:
        for q in done:
            if q.kind != p.kind:
                continue
            if (p.left <= q.right + gap and q.left <= p.right + gap and
                    p.top <= q.bottom + gap and q.top <= p.bottom + gap):
                a = q.area + p.area
                q.x = (q.x * q.area + p.x * p.area) / a
                q.left, q.right = min(q.left, p.left), max(q.right, p.right)
                q.top, q.bottom = min(q.top, p.top), max(q.bottom, p.bottom)
                q.y = q.bottom - 0.30 * (q.bottom - q.top)
                q.area = a
                break
        else:
            done.append(p)
    return done


def _mark_king(img: np.ndarray, board: Board, ps: list[Propae]) -> None:
    """The King is a brown Propae near the centre wearing a red-and-gold crown."""
    for p in ps:
        # it rises in the middle of the floor and is bigger than the others
        if p.kind != "brown" or board.norm(p.x, p.bottom) > 0.45:
            continue
        w = p.right - p.left
        y0 = int(max(0, p.top - 0.7 * w))
        y1 = int(p.top + 0.3 * w)
        x0, x1 = int(p.left - 0.1 * w), int(p.right + 0.1 * w)
        if y1 <= y0 or x1 <= x0 or w < 0.085 * board.ax:
            continue
        h, s, v = hsv(_bgr(img)[y0:y1:2, max(0, x0):x1:2])
        red = ((h <= 4) | (h >= 172)) & (s >= 160) & (v >= 80)
        gold = (h >= 18) & (h <= 34) & (s >= 140) & (v >= 120)
        if red.sum() >= 8 and gold.sum() >= 8:
            p.kind = "king"


def find_ring(img: np.ndarray, board: Board) -> Ring | None:
    """The bright green hammer ring (its size grows after hitting the King)."""
    bx, by, bw, bh = board.bbox
    H, W = img.shape[:2]
    y0, y1 = max(0, by - bh // 4), min(H, by + bh)
    x0, x1 = max(0, bx), min(W, bx + bw)
    a = _bgr(img)[y0:y1:STEP, x0:x1:STEP].astype(np.int16)
    b, g, r = a[..., 0], a[..., 1], a[..., 2]
    m = (g > 150) & (r < 120) & (b < 120) & (g - r > 90)
    if m.sum() < 20:
        return None
    comps = sorted(label(m), key=len, reverse=True)
    pts = comps[0]
    for c in comps[1:]:  # the hammer handle can cut the ring in two
        if len(c) > 0.2 * len(comps[0]):
            pts = np.vstack([pts, c])
    ys, xs = pts[:, 0], pts[:, 1]
    rx = (xs.max() - xs.min()) / 2 * STEP
    ry = (ys.max() - ys.min()) / 2 * STEP
    if rx < 6:
        return None
    return Ring(x=x0 + (xs.max() + xs.min()) / 2 * STEP, y=y0 + (ys.max() + ys.min()) / 2 * STEP,
                rx=rx, ry=ry)


# ----------------------------------------------------------------------------- buttons
def _button(img: np.ndarray, want: str) -> tuple[int, int] | None:
    """Round button in the panel at the right edge of the screen."""
    H, W = img.shape[:2]
    x0 = int(W * 0.78)
    step = 3
    a = _bgr(img)[int(H * 0.3):int(H * 0.95):step, x0::step].astype(np.int16)
    b, g, r = a[..., 0], a[..., 1], a[..., 2]
    if want == "blue":
        m = (b > 115) & (b < 200) & (g > 70) & (g < 135) & (r < 80) & (b - r > 70)
    else:
        m = (r > 120) & (r < 200) & (g < 75) & (b < 85) & (r - g > 70)
    if m.sum() < 30:
        return None
    best = max(label(m), key=len)
    if len(best) * step * step < (0.018 * H) ** 2:
        return None
    ys, xs = best[:, 0], best[:, 1]
    return (x0 + int(xs.mean() * step), int(H * 0.3) + int(ys.mean() * step))


def find_play_again(img: np.ndarray) -> tuple[int, int] | None:
    """The blue Play Again button appears above the red Quit button when time runs out."""
    blue = _button(img, "blue")
    red = _button(img, "red")
    if blue is None or red is None:
        return None
    if not (red[1] > blue[1] and abs(red[0] - blue[0]) < 0.03 * img.shape[1]):
        return None
    return blue


def quit_visible(img: np.ndarray) -> bool:
    return _button(img, "red") is not None


# ----------------------------------------------------------------------------- score
# 7-segment display above the board. Unlit segments glow dim red, so the "any red" mask
# shows every digit's full 8 and gives stable digit boxes; lit = bright red.
_SEGS = {  # (u, v) inside the digit box before slant: a b c d e f g
    "a": (0.50, 0.05), "b": (0.86, 0.28), "c": (0.86, 0.72), "d": (0.50, 0.95),
    "e": (0.12, 0.72), "f": (0.12, 0.28), "g": (0.50, 0.50)}
_DIGITS = {"abcdef": 0, "bc": 1, "abdeg": 2, "abcdg": 3, "bcfg": 4, "acdfg": 5,
           "acdefg": 6, "abc": 7, "abcdefg": 8, "abcdfg": 9, "abcf": 7, "bcf": 1}
SLANT = 0.06  # horizontal lean of the digits, as a fraction of their height
PITCH = 0.884  # digit spacing / digit height
DIGIT_W = 0.62  # digit width / digit height


def _runs(v: np.ndarray) -> list[tuple[int, int]]:
    pad = np.concatenate([[0], v.astype(np.int8), [0]])
    d = np.diff(pad)
    return list(zip(np.nonzero(d == 1)[0].tolist(), np.nonzero(d == -1)[0].tolist()))


def read_score(img: np.ndarray, board: Board) -> int | None:
    """Read the 6-digit SCORE. Returns None when the display can't be read cleanly."""
    bx, by, bw, bh = board.bbox
    H, W = img.shape[:2]
    y0, y1 = max(0, int(by - 0.42 * bh)), max(1, int(by - 0.02 * bh))
    x0, x1 = max(0, int(bx + 0.30 * bw)), min(W, int(bx + 0.85 * bw))
    a = _bgr(img)[y0:y1, x0:x1].astype(np.int16)
    b, g, r = a[..., 0], a[..., 1], a[..., 2]
    red = (r > 60) & (r > 2 * g + 10) & (r > 1.5 * b)
    lit = (r > 165) & (g < 120) & (b < 140) & (r > g + 80)
    if red.sum() < 50:
        return None
    # rows of the digit band: the tallest dense band of red rows
    rows = red.sum(1) > 0.04 * red.shape[1]
    bands = [s for s in _runs(rows) if s[1] - s[0] > 0.02 * bh]
    if not bands:
        return None
    ry0, ry1 = max(bands, key=lambda s: s[1] - s[0])
    # Scores are multiples of 50, so the last digit is always a fully lit 0: its box
    # gives the right edge and the digit size; the other five sit at a fixed pitch.
    cols = lit[ry0:ry1].sum(0) > 0.15 * (ry1 - ry0)
    runs = [r_ for r_ in _runs(cols)]
    merged = []
    for s_, e_ in runs:
        if merged and s_ - merged[-1][1] <= 3:
            merged[-1] = (merged[-1][0], e_)
        else:
            merged.append((s_, e_))
    if not merged:
        return None
    e_ = merged[-1][1]
    h = ry1 - ry0
    wd, pitch = DIGIT_W * h, PITCH * h
    if cols[max(0, int(e_ - wd)):e_].sum() < 0.35 * h:  # the last digit must be a "0"
        return None
    digits = [(int(e_ - wd - k * pitch), int(e_ - k * pitch)) for k in range(5, -1, -1)]
    if digits[0][0] < 0:
        return None
    h = ry1 - ry0
    out = 0
    for s, e in digits:
        w = e - s
        inner = w - SLANT * h
        on = ""
        for name, (u, v) in _SEGS.items():
            x = int(s + inner * u + SLANT * h * (1 - v))
            y = int(ry0 + v * h)
            if name in "adg":   # horizontal bar: look along a short vertical line
                dx, dy = 2, max(2, int(0.07 * h))
            else:               # vertical bar: look along a short horizontal line
                dx, dy = max(2, int(0.18 * w)), 2
            win = lit[max(0, y - dy):y + dy + 1, max(0, x - dx):x + dx + 1]
            if win.size and win.mean(axis=1 if name in "adg" else 0).max() > 0.45:
                on += name
        d = _DIGITS.get(on)
        if d is None:
            return None
        out = out * 10 + d
    if out % 50:
        return None
    return out
