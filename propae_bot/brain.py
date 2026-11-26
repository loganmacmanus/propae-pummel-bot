"""Choose where to swing next.

Rules of thumb, in order:
1. Never swing where the hammer could touch an indigo (-200) Propae.
2. The King is worth the most: hitting it makes the hammer much bigger for a while.
3. Gold next: per the wiki, gold hits in a row pay +200, +300, +400, +500 then +1,000,
   and every 4th gold hit spawns the King.
4. Otherwise, the best points per second: worth of everything under the hammer divided by
   the time to get there. Propaes that have been up a while get a bonus (they sink soon).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .tracker import Track
from .vision import Board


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
    mouse_speed: float = 4200  # px/s, for travel-time estimates
    swing_time: float = 0.12   # s per swing on top of travel
    effect_window: float = 0.7 # ignore new "gold" right where we just swung (POW! text)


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

    def note_swing(self, x: float, y: float, now: float) -> None:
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

    def is_safe(self, x: float, y: float, tracks: list[Track], rx: float, ry: float) -> bool:
        """True if a swing centred at (x, y) keeps clear of every indigo Propae."""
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
        bad = [t for t in tracks if t.kind == "indigo"]
        good = [t for t in tracks if t.value > 0 and not self._is_effect(t, rx, ry)]
        if not good:
            return None

        def dist(ax, ay, bx, by):
            return math.hypot((ax - bx) / rx, (ay - by) / ry)

        def safe(ax, ay) -> bool:
            return self.is_safe(ax, ay, bad, rx, ry)

        def swingable(t: Track) -> bool:
            if t.swings >= p.max_swings:
                return False
            return t.swings == 0 or now - t.swung_at >= p.retry_after

        best: Aim | None = None
        best_score = 0.0
        for t in good:
            if not swingable(t):
                continue
            fx, fy = _foot(t)
            options = [(fx, fy)]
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
                break  # the first safe option is the closest to the body; good enough
        return best
