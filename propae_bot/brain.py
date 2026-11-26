"""Choose where to swing next.

Rules of thumb, in order:
1. Never swing where the hammer could touch an indigo (-200) Propae.
2. The King is worth the most: it takes about five hits in a row (+200, +300, +400,
   +500, +1,000), then the hammer gets ~3x bigger for ~10 s. Keep hitting it until it's
   gone. While the big hammer lasts no -200 Propaes spawn, so the keep-out is dropped and
   the ring is centred on groups.
3. Gold next: per the wiki, gold hits in a row pay +200, +300, +400, +500 then +1,000,
   and every 4th gold hit spawns the King.
4. Otherwise, the best points per second: worth of everything under the hammer divided by
   the time to get there. Propaes that have been up a while get a bonus (they sink soon).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .tracker import Track
from .vision import VALUES, Board


@dataclass
class Aim:
    x: float
    y: float
    value: int          # points expected under the hammer
    targets: list[int]  # track ids under the hammer
    main: int           # the track we chose this aim for


@dataclass
class BrainParams:
    safety: float = 1.45       # indigo keep-out radius, in hammer-ring radii
    cover: float = 0.80        # a Propae counts as "under the hammer" within this many radii
    retry_after: float = 0.50  # swing again at a Propae still up this long after a swing
    max_swings: int = 3
    king_retry: float = 0.10   # the King takes ~5 hits (+200..+1000) then gives the big hammer
    king_max: int = 20         # cap per King, in case a "King" is a misread Propae
    king_grace: float = 0.8    # keep hitting the King's spot this long after last seeing it
    mouse_speed: float = 4200  # px/s, for travel-time estimates
    swing_time: float = 0.12   # s per swing on top of travel
    effect_window: float = 0.7 # ignore new "gold" right where we just swung (POW! text)


KING_SPOT = (0.03, -0.24)
KING_LOCK = -1  # Aim.main when locked on a King that is hidden this frame  # in board half-widths / half-heights from the centre

# How much the bot wants each kind (not just its points: gold leads to the King).
PRIORITY = {"brown": 100, "lavender": 250, "lightblue": 750, "gold": 1100, "king": 4000,
            "indigo": -200}


def _foot(t: Track) -> tuple[float, float]:
    return t.x, t.y


class Brain:
    def __init__(self, board: Board, params: BrainParams | None = None):
        self.board = board
        self.p = params or BrainParams()
        self.swings: list[tuple[float, float, float]] = []  # (x, y, time)
        # Big hammer (after the King): no -200 Propaes spawn while it lasts, so the bot
        # stops keeping its distance from them and just covers as many points as it can.
        self.big = False
        self.king_seen = -1e9   # last time a King was seen at the King's spot
        self.king_last = -1e9   # last swing at the King
        self.king_swings = 0
        self.chose_king = False  # was the last choice a swing at the King?

    def note_swing(self, x: float, y: float, now: float) -> None:
        if self.chose_king:
            self.king_last = now
            self.king_swings += 1
        self.swings.append((x, y, now))
        self.swings = [s for s in self.swings if now - s[2] < 2.0]

    def _is_effect(self, t: Track, rx: float, ry: float) -> bool:
        """A gold blob that popped up where we just swung is the POW! burst, not a Propae."""
        if t.kind != "gold":
            return False
        for x, y, ts in self.swings:
            if 0 <= t.first - ts < self.p.effect_window and \
                    math.hypot((t.x - x) / rx, (t.y - y) / ry) < 1.6:
                return True
        return False

    def king_spot(self) -> tuple[float, float]:
        """Where the King stands (the ring lands here when a player hits it), measured
        in the owner's recording: a bit right of centre, a quarter of the way up."""
        return (self.board.cx + KING_SPOT[0] * self.board.ax,
                self.board.cy + KING_SPOT[1] * self.board.ay)

    def is_safe(self, x: float, y: float, tracks: list[Track], rx: float, ry: float) -> bool:
        """True if a swing centred at (x, y) keeps clear of every indigo Propae."""
        if self.big:
            return self.board.norm(x, y) < 0.98
        for b in tracks:
            if b.kind != "indigo":
                continue
            pad = 0.5 * (b.right - b.left) / rx
            bx, by = _foot(b)
            if math.hypot((x - bx) / rx, (y - by) / ry) < self.p.safety + pad:
                return False
        return self.board.norm(x, y) < 0.98

    def choose(self, tracks: list[Track], now: float, cursor: tuple[float, float],
               rx: float, ry: float, reachable=lambda x, y: True) -> Aim | None:
        """Best swing, or None. `cursor` is where the ring is now; `reachable(x, y)` says
        whether the hammer can be put there at all."""
        p = self.p
        self.chose_king = False
        bad = [] if self.big else [t for t in tracks if t.kind == "indigo"]
        good = [t for t in tracks if t.value > 0 and not self._is_effect(t, rx, ry)]
        if not good:
            return None

        def dist(ax, ay, bx, by):
            return math.hypot((ax - bx) / rx, (ay - by) / ry)

        def safe(ax, ay) -> bool:
            return self.is_safe(ax, ay, bad, rx, ry)

        def swingable(t: Track) -> bool:
            if t.kind == "king":  # keep hammering it until it's gone
                return t.swings < p.king_max and (t.swings == 0 or
                                                  now - t.swung_at >= p.king_retry)
            if t.swings >= p.max_swings:
                return False
            return t.swings == 0 or now - t.swung_at >= p.retry_after

        # While a King is up, hit ONLY the King, back to back. Its +200..+1,000 hit chain
        # resets if you hit something else in between (seen live), and the big hammer
        # only comes at the end of the chain.
        # The King always stands at the same spot; hit that spot (its body is tall and
        # half-hidden by the hammer, so its outline is a poor aim point). Anything called
        # "King" far from that spot is a misread. Once a King is seen, stay locked on it
        # even while the hammer hides it, until it has been gone a moment or the big
        # hammer arrives: hitting anything else in between resets its hit chain.
        kx, ky = self.king_spot()
        kings = [t for t in good if t.kind == "king" and
                 math.hypot((t.x - kx) / self.board.ax, (t.bottom - ky) / self.board.ay) < 0.3]
        if kings and not self.big:
            if now - self.king_seen > 2.0:
                self.king_swings = 0          # a new King
            self.king_seen = now
        if not self.big and now - self.king_seen < p.king_grace and                 self.king_swings < p.king_max:
            if now - self.king_last < p.king_retry:
                return None  # next hit on the King in a moment, nothing else
            if self.is_safe(kx, ky, bad, rx, ry) and reachable(kx, ky):
                ids = [k.id for k in kings]
                self.chose_king = True
                return Aim(kx, ky, VALUES["king"], ids, ids[0] if ids else KING_LOCK)
        good = [t for t in good if t.kind != "king" or t in kings]

        best: Aim | None = None
        best_score = 0.0
        for t in good:
            if not swingable(t):
                continue
            fx, fy = _foot(t)
            options = [(fx, fy)]
            if self.big and t.kind != "king":
                # big ring: centre it on the group around this Propae to hit them all
                grp = [u for u in good if dist(fx, fy, *_foot(u)) <= 1.4 * p.cover]
                if len(grp) > 1:
                    gx = sum(u.x for u in grp) / len(grp)
                    gy = sum(u.y for u in grp) / len(grp)
                    if dist(gx, gy, fx, fy) <= 0.7 * p.cover:
                        options.insert(0, (gx, gy))
            # if an indigo is close, try sliding the aim away from it a little
            near = [b for b in bad if dist(fx, fy, *_foot(b)) < p.safety + 1.2]
            if near:
                nb = min(near, key=lambda b: dist(fx, fy, *_foot(b)))
                bx, by = _foot(nb)
                dx, dy = (fx - bx) / rx, (fy - by) / ry
                n = math.hypot(dx, dy) or 1.0
                for k in (0.3, 0.55):
                    options.append((fx + dx / n * k * rx, fy + dy / n * k * ry))
            for ax, ay in options:
                if not safe(ax, ay) or not reachable(ax, ay):
                    continue
                under = [u for u in good if dist(ax, ay, *_foot(u)) <= p.cover and
                         (u is t or swingable(u))]
                if t not in under:
                    continue
                value = sum(PRIORITY[u.kind] for u in under)
                travel = math.hypot(ax - cursor[0], ay - cursor[1]) / p.mouse_speed
                urgency = 1.0 + 0.4 * min(1.0, max(0.0, t.age(now) - 0.8) / 0.6)
                score = value * urgency / (travel + p.swing_time)
                if score > best_score:
                    best_score = score
                    best = Aim(ax, ay, sum(u.value for u in under), [u.id for u in under], t.id)
                if not self.big:
                    break  # the first safe option is the closest to the body; good enough
        return best
