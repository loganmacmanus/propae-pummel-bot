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
def _fit_circle(x: np.ndarray, y: np.ndarray) -> tuple[float, float, float]:
    """Least-squares circle through points: x^2 + y^2 + D x + E y + F = 0."""
    A = np.stack([x, y, np.ones_like(x)], 1)
    rhs = -(x * x + y * y)
    (D, E, F), *_ = np.linalg.lstsq(A, rhs, rcond=None)
    cx, cy = -D / 2, -E / 2
    return cx, cy, float(np.sqrt(max(cx * cx + cy * cy - F, 1.0)))


def find_board(img: np.ndarray) -> Board | None:
    """Find the glowing cyan rim of the game floor. Seen from the fixed camera the rim is
    an ellipse; squash y by its height/width ratio and it becomes a circle, which can be
    fitted even when the hammer or Propaes hide parts of the rim. The ratio depends on
    the window's shape (and recordings are stretched), so it is measured each time.
    In the arcade (not playing) the machines are small, so a minimum size also tells us
    a game view is open."""
    H, W = img.shape[:2]
    step = 4
    a = _bgr(img)[::step, ::step].astype(np.int16)
    b, g, r = a[..., 0], a[..., 1], a[..., 2]
    cyan = (b > 190) & (g > 140) & (r < 160) & (b - r > 70)
    comps = [c for c in label(cyan) if len(c) >= 25]
    if not comps:
        return None
    comps.sort(key=len, reverse=True)
    raw = [(c[:, 1].astype(np.float64) * step, c[:, 0].astype(np.float64) * step)
           for c in comps]
    q0 = RIM_RATIO
    pts = [(x, y / q0) for x, y in raw]
    best = None
    for seed in range(min(3, len(comps))):
        xs, ys = pts[seed]
        if xs.max() - xs.min() < 0.12 * W:
            continue
        cx, cy, R = _fit_circle(xs, ys)
        keep = []
        for _ in range(2):  # add every piece that lies on the same circle, refit
            keep = [i for i, (px, py) in enumerate(pts)
                    if abs(np.hypot(px - cx, py - cy) - R).mean() < 0.045 * R]
            if not keep:
                break
            X = np.concatenate([pts[i][0] for i in keep])
            Y = np.concatenate([pts[i][1] for i in keep])
            cx, cy, R = _fit_circle(X, Y)
        if not keep or R < 0.18 * W or R > 0.45 * W:
            continue
        # the support must go round a good part of the rim, not one short arc
        ang = np.arctan2(Y - cy, X - cx)
        spread = len(np.unique(np.floor((ang + np.pi) / (np.pi / 8))))
        if spread < 7:
            continue
        support = sum(len(comps[i]) for i in keep)
        if best is None or support > best[0]:
            best = (support, keep)
    if best is None:
        return None
    keep = best[1]
    Xr = np.concatenate([raw[i][0] for i in keep])
    Yr = np.concatenate([raw[i][1] for i in keep])
    fit = None
    for q in np.arange(0.56, 0.78, 0.01):  # measure the ellipse's height/width ratio
        cx, cy, R = _fit_circle(Xr, Yr / q)
        res = np.abs(np.hypot(Xr - cx, Yr / q - cy) - R).mean() / R
        if fit is None or res < fit[0]:
            fit = (res, q, cx, cy * q, R)
    _, q, cx, cy, R = fit
    # fitted line runs along the middle of the rim; the floor starts just inside it
    return Board(cx=cx, cy=cy, ax=R * 0.975, ay=R * q * 0.968)


RIM_RATIO = 0.66  # starting guess for rim height / width (measured per image)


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


_LUT = None
GREEN = 6  # the hammer ring, only in the fast lookup table


def _build_lut() -> np.ndarray:
    """Colour -> class table over 6-bit-per-channel colours (built once, ~0.3 s), from the
    same rules as classify(). One table lookup per pixel is ~4x faster than the HSV maths."""
    q = np.arange(64, dtype=np.int32) * 4 + 2
    B_, G_, R_ = np.meshgrid(q, q, q, indexing="ij")
    cols = np.stack([B_.ravel(), G_.ravel(), R_.ravel()], 1).astype(np.uint8).reshape(-1, 1, 3)
    lut = classify(cols)[:, 0].copy()
    b, g, r = cols[:, 0, 0].astype(np.int16), cols[:, 0, 1].astype(np.int16), cols[:, 0, 2].astype(np.int16)
    lut[(g > 150) & (r < 120) & (b < 120) & (g - r > 90)] = GREEN
    return lut


def classify_fast(crop: np.ndarray, keep: np.ndarray | None = None) -> np.ndarray:
    """classify() through the lookup table (plus GREEN for the hammer ring)."""
    global _LUT
    if _LUT is None:
        _LUT = _build_lut()
    a = _bgr(crop)
    idx = ((a[..., 0].astype(np.int32) >> 2) << 12) | ((a[..., 1].astype(np.int32) >> 2) << 6)         | (a[..., 2].astype(np.int32) >> 2)
    cls = _LUT[idx]
    if keep is not None:
        cls = np.where(keep, cls, NONE).astype(np.uint8)
    return cls


_mask_cache: dict = {}


def _floor_mask(board: Board, shape, x0: int, top: int, step: int = STEP) -> np.ndarray:
    """Pixels whose foot (a bit lower on screen) is on the floor. Cached per board."""
    key = (round(board.cx), round(board.cy), round(board.ax), round(board.ay), shape, x0, top,
           step)
    m = _mask_cache.get(key)
    if m is None:
        yy, xx = np.mgrid[0:shape[0], 0:shape[1]]
        X = x0 + xx * step
        Y = top + yy * step
        m = board.norm(X, Y + 0.05 * 2 * board.ay) < 1.0
        _mask_cache.clear()
        _mask_cache[key] = m
    return m


def find_propaes(img: np.ndarray, board: Board, min_size: float = 0.022, step: int = STEP,
                 fast: bool = False) -> list[Propae]:
    """All Propaes standing on the floor, with an aim point and a kind. `step` = which
    pixels to look at (1 on an already half-size picture); `fast` = lookup-table colours."""
    STEP = step  # noqa: N806
    bx, by, bw, bh = board.bbox
    H, W = img.shape[:2]
    # include a margin above the board: Propaes at the back stick out over the rim
    top = max(0, int(by - 0.15 * bh))
    x0, x1 = max(0, bx), min(W, bx + bw)
    y1 = min(H, by + bh)
    crop = img[top:y1:STEP, x0:x1:STEP]
    keep = _floor_mask(board, crop.shape[:2], x0, top, STEP)
    cls = classify_fast(crop, keep) if fast else classify(crop, keep)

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


def find_indigo(img: np.ndarray, board: Board, x0: float = 0, y0: float = 0,
                min_size: float = 0.018) -> list[tuple]:
    """Indigo (-200) Propaes in a small close-up image whose top-left corner sits at
    (x0, y0) in the board's coordinates: (x, y aim point, width) each, in the image's own
    pixels. Used right before a click, so it is a little more eager than find_propaes,
    but it uses the same floor mask and shape checks (the rim glow is dark blue too)."""
    small = img[::STEP, ::STEP]
    yy, xx = np.mgrid[0:small.shape[0], 0:small.shape[1]]
    keep = board.norm(x0 + xx * STEP, y0 + yy * STEP + 0.05 * 2 * board.ay) < 1.0
    cls = classify(small, keep)
    m = cls == INDIGO
    min_px = (min_size * 2 * board.ax / STEP) ** 2
    if m.sum() < min_px:
        return []
    out = []
    for comp in label(m):
        n = len(comp)
        if n < min_px:
            continue
        ys, xs = comp[:, 0], comp[:, 1]
        w = xs.max() - xs.min() + 1
        h = ys.max() - ys.min() + 1
        if n / (w * h) < 0.25 or w > 2.3 * h:
            continue
        out.append((xs.mean() * STEP, (ys.max() - 0.3 * h) * STEP, w * STEP))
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


def find_ring(img: np.ndarray, board: Board | None = None, step: int = STEP) -> Ring | None:
    """The bright green hammer ring (its size grows after hitting the King). With a board,
    search the floor area; without one, search the whole (small) image."""
    H, W = img.shape[:2]
    if board is not None:
        bx, by, bw, bh = board.bbox
        y0, y1 = max(0, by - bh // 4), min(H, by + bh)
        x0, x1 = max(0, bx), min(W, bx + bw)
    else:
        x0, y0, x1, y1 = 0, 0, W, H
    a = _bgr(img)[y0:y1:step, x0:x1:step].astype(np.int16)
    b, g, r = a[..., 0], a[..., 1], a[..., 2]
    m = (g > 150) & (r < 120) & (b < 120) & (g - r > 90)
    if m.sum() < 12:
        return None
    comps = sorted(label(m), key=len, reverse=True)
    pts = comps[0]
    for c in comps[1:]:  # the hammer handle can cut the ring in two
        if len(c) > 0.2 * len(comps[0]):
            pts = np.vstack([pts, c])
    ys, xs = pts[:, 0], pts[:, 1]
    rx = (xs.max() - xs.min()) / 2 * step
    ry = (ys.max() - ys.min()) / 2 * step
    if rx < 6:
        return None
    return Ring(x=x0 + (xs.max() + xs.min()) / 2 * step, y=y0 + (ys.max() + ys.min()) / 2 * step,
                rx=rx, ry=ry)


# ----------------------------------------------------------------------------- buttons
def _round_buttons(img: np.ndarray, want: str) -> list[tuple[int, int, int]]:
    """Solid round buttons (x, y, diameter) in the right part of the screen. The player
    list and chat also have red/blue bits, so only filled circles of button size count."""
    H, W = img.shape[:2]
    x0, y0 = int(W * 0.6), int(H * 0.2)
    step = 2
    a = _bgr(img)[y0::step, x0::step].astype(np.int16)
    b, g, r = a[..., 0], a[..., 1], a[..., 2]
    if want == "blue":
        m = (b > 115) & (b < 210) & (g > 65) & (g < 140) & (r < 85) & (b - r > 70)
    else:
        m = (r > 115) & (r < 210) & (g < 80) & (b < 90) & (r - g > 65)
    out = []
    for comp in label(m):
        n = len(comp)
        if n * step * step < (0.035 * H) ** 2:
            continue
        ys, xs = comp[:, 0], comp[:, 1]
        w = (xs.max() - xs.min() + 1) * step
        h = (ys.max() - ys.min() + 1) * step
        if not (0.045 * H <= w <= 0.13 * H and 0.8 <= w / h <= 1.25):
            continue
        if not 0.55 <= n * step * step / (w * h) <= 0.88:  # a disc fills ~0.7 of its box
            continue
        out.append((x0 + int(xs.mean() * step), y0 + int(ys.mean() * step), int((w + h) / 2)))
    return out


def find_quit(img: np.ndarray) -> tuple[int, int, int] | None:
    reds = _round_buttons(img, "red")
    return max(reds, key=lambda t: t[2]) if reds else None


def end_buttons(img: np.ndarray):
    """(Quit button, Play Again position) - either can be None. The blue Play Again button
    appears straight above the red Quit button, the same size and about three
    button-widths higher, when time runs out."""
    q = find_quit(img)
    if q is None:
        return None, None
    qx, qy, d = q
    for x, y, bd in _round_buttons(img, "blue"):
        if abs(x - qx) < 0.35 * d and 2.3 * d < qy - y < 4.2 * d and 0.75 < bd / d < 1.33:
            return q, (x, y)
    return q, None


def find_play_again(img: np.ndarray) -> tuple[int, int] | None:
    return end_buttons(img)[1]


def quit_visible(img: np.ndarray) -> bool:
    return find_quit(img) is not None


def find_play_prompt(img: np.ndarray) -> tuple[int, int] | None:
    """The "[F] Play Propae Pummel" bubble shown when standing at a machine: a round blue
    key badge with a dark purple bubble to its right. Only counted when the red-orange
    PROPAE PUMMEL signs are in view too, so F is never pressed at some other machine."""
    H, W = img.shape[:2]
    step = 2
    y0, y1, x0, x1 = int(0.3 * H), int(0.8 * H), int(0.25 * W), int(0.75 * W)
    a = _bgr(img)[y0:y1:step, x0:x1:step].astype(np.int16)
    b, g, r = a[..., 0], a[..., 1], a[..., 2]
    badge = (abs(b - 199) < 35) & (abs(g - 129) < 35) & (abs(r - 51) < 35)
    bubble = (abs(b - 104) < 22) & (abs(g - 57) < 20) & (abs(r - 51) < 20)
    found = None
    for comp in label(badge):
        ys, xs = comp[:, 0], comp[:, 1]
        w = (xs.max() - xs.min() + 1) * step
        h = (ys.max() - ys.min() + 1) * step
        if not (0.025 * H <= w <= 0.09 * H and 0.75 <= w / h <= 1.33):
            continue
        cy = int(ys.mean())
        xr = xs.max() + 1
        band = bubble[max(0, cy - h // (2 * step)):cy + h // (2 * step) + 1,
                      xr:xr + int(4 * w / step)]
        if band.size and band.mean() > 0.35:
            found = (x0 + int(xs.mean() * step), y0 + cy * step)
            break
    if found is None:
        return None
    # the PROPAE PUMMEL signs (red-orange letters) must be in the upper part of the view
    h_, s_, v_ = hsv(_bgr(img)[:int(0.45 * H):3, ::3])
    sign = ((h_ <= 10) | (h_ >= 172)) & (s_ >= 140) & (v_ >= 160)
    if sign.sum() * 9 < 0.0008 * H * W:
        return None
    return found


# ----------------------------------------------------------------------------- score
# 7-segment display above the board. Unlit segments glow dim red, so the "any red" mask
# shows every digit's full 8 and gives stable digit boxes; lit = bright red.
_SEGS = {  # (u, v) inside the digit box before slant: a b c d e f g
    "a": (0.50, 0.05), "b": (0.86, 0.28), "c": (0.86, 0.72), "d": (0.50, 0.95),
    "e": (0.12, 0.72), "f": (0.12, 0.28), "g": (0.50, 0.50)}
_DIGITS = {"abcdef": 0, "bc": 1, "abdeg": 2, "abcdg": 3, "bcfg": 4, "acdfg": 5,
           "acdefg": 6, "abc": 7, "abcdefg": 8, "abcdfg": 9, "abcf": 7, "bcf": 1}
SLANT = 0.0078  # horizontal lean of the digits, as a fraction of the board half-width
# Horizontal sizes come from the board's width (vertical sizes from the digits' own
# height), so a shorter or wider window doesn't throw the boxes off.
PITCH = 0.1149    # digit spacing / board half-width
DIGIT_W = 0.090   # digit width / board half-width (a lit "0" is ~43 px at ax 477)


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
    # the digits are the lowest tall band (the PROPAE PUMMEL title is above them)
    bands = [s_ for s_ in bands if s_[1] - s_[0] < 0.16 * bh] or bands
    ry0, ry1 = max(bands, key=lambda s: s[0])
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
    wd, pitch = DIGIT_W * board.ax, PITCH * board.ax
    if cols[max(0, int(e_ - wd)):e_].sum() < 0.55 * wd:  # the last digit must be a "0"
        return None
    digits = [(int(e_ - wd - k * pitch), int(e_ - k * pitch)) for k in range(5, -1, -1)]
    if digits[0][0] < 0:
        return None
    h = ry1 - ry0
    out = 0
    for s, e in digits:
        w = e - s
        lean = SLANT * board.ax
        inner = w - lean
        on = ""
        for name, (u, v) in _SEGS.items():
            x = int(s + inner * u + lean * (1 - v))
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


def disconnected(img: np.ndarray) -> bool:
    """Roblox's "Disconnected" dialog (idle kick, lost connection): a flat dark-grey box in
    the middle of the screen with a white Reconnect button, over a blurred game."""
    H, W = img.shape[:2]
    a = _bgr(img)[int(0.36 * H):int(0.64 * H):2, int(0.39 * W):int(0.61 * W):2].astype(np.int16)
    b, g, r = a[..., 0], a[..., 1], a[..., 2]
    grey = (abs(b - g) < 6) & (abs(g - r) < 6) & (b > 45) & (b < 75)
    white = (b > 225) & (g > 225) & (r > 225)
    return grey.mean() > 0.45 and 0.01 < white.mean() < 0.2


def find_king(img: np.ndarray, board: Board) -> tuple[float, float, float] | None:
    """The King by its red cape: no other Propae has red, and the cape stays visible when
    the hammer hides the crown or splits the body. Returns (x, cape_bottom, cape_px) in
    image px, or None. Searched in the middle part of the floor only (the red SCORE
    digits are above the board; red '-200' pop-ups are thin text, not a solid cape)."""
    H, W = img.shape[:2]
    x0 = int(max(0, board.cx - 0.55 * board.ax))
    x1 = int(min(W, board.cx + 0.55 * board.ax))
    y0 = int(max(0, board.cy - 1.0 * board.ay))
    y1 = int(min(H, board.cy + 0.35 * board.ay))
    st = 2
    h, s, v = hsv(_bgr(img)[y0:y1:st, x0:x1:st])
    red = (((h <= 5) | (h >= 170)) & (s >= 150) & (v >= 60) & (v <= 235))
    min_px = (0.045 * board.ax / st) ** 2
    if red.sum() < min_px:
        return None
    comps = sorted(label(red), key=len, reverse=True)
    comps = [c for c in comps if len(c) >= 0.25 * min_px][:3]
    if not comps or sum(len(c) for c in comps) < min_px:
        return None
    pts = np.vstack(comps)
    ys, xs = pts[:, 0], pts[:, 1]
    if (xs.max() - xs.min()) * st > 0.4 * board.ax:  # cape is compact, not scattered text
        return None
    return (x0 + xs.mean() * st, y0 + np.percentile(ys, 95) * st, len(pts) * st * st)
