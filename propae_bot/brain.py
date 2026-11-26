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
    retry_after: float = 0.30  # swing again at a Propae still up this long after a swing
    gold_retry: float = 0.25   # golds summon the King: retry fast
    gold_max: int = 5
    max_swings: int = 3
    king_retry: float = 0.10   # the click itself waits for the 0.2 s hammer cooldown
    king_max: int = 30         # cap per King, in case a "King" is a misread Propae
    skip_kings: int = 0        # experiment: leave the first N Kings alone
    gold_during_king: bool = False  # experiment: hit golds even during a King chain
    king_lock_max: float = 4.0  # a real King goes down in ~2-3 s; never lock longer
    king_grace: float = 1.5    # keep hitting the King's spot this long after last seeing it (the hammer hides it)
    mouse_speed: float = 4200  # px/s, for travel-time estimates
    swing_time: float = 0.12   # s per swing on top of travel
    effect_window: float = 0.7 # ignore new "gold" right where we just swung (POW! text)


KING_SPOT = (0.03, -0.24)
KING_LOCK = -1  # Aim.main when locked on a King that is hidden this frame
SWEEP = -2      # Aim.main for a big-hammer sweep slam with no particular target  # in board half-widths / half-heights from the centre

# How much the bot wants each kind (not just its points: gold leads to the King).
PRIORITY = {"brown": 100, "lavender": 300, "lightblue": 900, "gold": 6000, "king": 9000,
            "indigo": -200}


def ripeness(age: float) -> float:
    """How good a moment it is to swing at a Propae that has been up `age` seconds.
    Measured live against the SCORE display (tools/landing.py): clicks at Propaes up
    under 0.7 s landed ~90% of the time, 0.7-1.1 s 62%, older 41% (they sink before the
    slam, which lands ~0.13 s after the click). Old ones are not swung at at all (see
    MAX_AGE); this just leans slightly towards fresher ones."""
    if age < FRESH:
        return 1.0
    return 0.35  # older: often sinks before the slam, so only when nothing fresher is up


FRESH = 0.65         # up to here a click lands ~90-100%; older ones only as a fallback
MAX_AGE = 1.2        # never swing at a Propae that has been up longer than this
MAX_AGE_GOLD = 1.2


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
        self.why: dict = {}      # debug: per gold/lightblue track id, why it wasn't chosen
        self._grid_key = None
        self._grid: list = []
        self._grid_i = 0
        self.king_start = -1e9
        self.king_cape = None    # (x, cape bottom, time) from vision.find_king
        self.king_appeared: list[float] = []
        self.skipping = False
        self.king_seen_skip = -1e9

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
        # Measured with the normal ring size: with the big hammer the ring covers most of
        # the board, and real golds were being ignored as "POW!" (seen live).
        nx, ny = 0.10 * self.board.ax, 0.10 * self.board.ay
        for x, y, ts in self.swings:
            if 0 <= t.first - ts < self.p.effect_window and \
                    math.hypot((t.x - x) / nx, (t.y - y) / ny) < 1.6:
                return True
        return False

    def _trace(self, tracks, good, now, rx, ry, reachable, swingable, safe, forced) -> None:
        """Debug log: why wasn't each gold / light blue chosen? (counts per track id)"""
        for t in tracks:
            if t.kind not in ("gold", "lightblue"):
                continue
            if forced:
                why = forced
            elif t not in good:
                why = "pow-filter"
            elif not swingable(t):
                why = "too-old" if t.age(now) > MAX_AGE else "swung-recently"
            elif not safe(t.x, t.y):
                why = "near-indigo"
            elif not reachable(t.x, t.y):
                why = "unreachable"
            else:
                why = "candidate"
            c = self.why.setdefault(t.id, {})
            c[why] = c.get(why, 0) + 1

    def _sweep(self, good, now, rx, ry, reachable, swingable) -> Aim | None:
        """Big hammer: cover the whole board. The floor is split into spots one big ring
        apart; each slam goes to the spot with the most points under it right now (golds
        count most), and when nothing is up it just moves to the next spot in turn, so
        Propaes rising there get flattened too. No -200s spawn during the big hammer."""
        key = (round(rx), round(ry))
        if self._grid_key != key:
            self._grid_key = key
            b = self.board
            pts = []
            stepx, stepy = 1.5 * rx, 1.5 * ry
            ny = int(b.ay // stepy) + 1
            for j in range(-ny, ny + 1):
                y = b.cy + j * stepy
                off = 0.5 * stepx if j % 2 else 0.0      # staggered rows
                nx = int(b.ax // stepx) + 1
                for i in range(-nx, nx + 1):
                    x = b.cx + i * stepx + off
                    if b.norm(x, y) < 0.92:
                        pts.append((x, y))
            pts.sort(key=lambda q: (q[1], q[0]))
            self._grid = pts
            self._grid_i = 0
        pts = [q for q in self._grid if reachable(*q)]
        if not pts:
            return None
        best, best_v = None, 0.0
        for x, y in pts:
            under = [u for u in good if swingable(u) and
                     math.hypot((u.x - x) / rx, (u.y - y) / ry) <= 1.0]
            v = sum(PRIORITY[u.kind] * ripeness(u.age(now)) for u in under)
            if v > best_v:
                best, best_v = (x, y, under), v
        if best is None:  # nothing up: keep sweeping
            self._grid_i = (self._grid_i + 1) % len(pts)
            x, y = pts[self._grid_i]
            return Aim(x, y, 0, [], SWEEP)
        x, y, under = best
        return Aim(x, y, sum(u.value for u in under), [u.id for u in under],
                   under[0].id if under else SWEEP)

    def king_active(self, now: float) -> bool:
        """Locked on a King right now?"""
        return (not self.big and now - self.king_seen < self.p.king_grace and
                self.king_swings < self.p.king_max and
                now - self.king_start < self.p.king_lock_max)

    def king_spot(self) -> tuple[float, float]:
        """Where the King stands (the ring lands here when a player hits it), measured
        in the owner's recording: a bit right of centre, a quarter of the way up."""
        return (self.board.cx + KING_SPOT[0] * self.board.ax,
                self.board.cy + KING_SPOT[1] * self.board.ay)

    def is_safe(self, x: float, y: float, tracks: list[Track], rx: float, ry: float) -> bool:
        """True if a swing centred at (x, y) keeps clear of every indigo Propae."""
        if self.big:
            return self.board.norm(x, y) < 0.98
        if self.skipping:  # keep the hammer off the King we're deliberately leaving alone
            kx, ky = self.king_spot()
            if math.hypot((x - kx) / rx, (y - ky) / ry) < 1.8:
                return False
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
        if not good and not self.big:  # (the big-hammer sweep keeps going regardless)
            return None

        def dist(ax, ay, bx, by):
            return math.hypot((ax - bx) / rx, (ay - by) / ry)

        def safe(ax, ay) -> bool:
            return self.is_safe(ax, ay, bad, rx, ry)

        def swingable(t: Track) -> bool:
            if t.kind == "king":  # keep hammering it until it's gone
                return t.swings < p.king_max and (t.swings == 0 or
                                                  now - t.swung_at >= p.king_retry)
            if self.big:  # the huge ring: anything still standing gets swung at again
                return (t.age(now) <= MAX_AGE_GOLD and t.swings < 8 and
                        (t.swings == 0 or now - t.swung_at >= 0.2))
            if t.age(now) > (MAX_AGE_GOLD if t.kind == "gold" else MAX_AGE):
                return False  # about to sink: the slam would land on an empty hole
            if t.kind == "gold":
                return t.swings < p.gold_max and (t.swings == 0 or
                                                  now - t.swung_at >= p.gold_retry)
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
        cape_fresh = self.king_cape is not None and now - self.king_cape[2] < 0.6
        if kings and not self.big:
            if now - max(self.king_seen, self.king_seen_skip) > 2.0:
                self.king_swings = 0          # a new King
                self.king_start = now
                self.king_appeared.append(now)
                # experiment: leave the first N Kings alone (see HANDOFF: does every gold
                # hit then spawn a King?)
                self.skipping = len(self.king_appeared) <= p.skip_kings
            if self.skipping:
                self.king_seen_skip = now
            else:
                self.king_seen = now
        if self.skipping:
            if now - self.king_seen_skip > 2.0:
                self.skipping = False
            good = [t for t in good if t.kind != "king"]
            kings = []
        if not kings and cape_fresh and self.king_active(now) and                 math.hypot((self.king_cape[0] - kx) / self.board.ax,
                           (self.king_cape[1] + 0.244 * self.board.ay - ky) / self.board.ay) < 0.3:
            self.king_seen = now              # its cape is still there, at its spot: still up
        if self.king_active(now):
            self._trace(tracks, good, now, rx, ry, reachable, swingable, safe, "king-lock")
            if now - self.king_last < p.king_retry:
                return None  # next hit on the King in a moment, nothing else
            if p.gold_during_king:
                # experiment: grab a fresh gold mid-chain (golds summon the next King)
                golds = [t for t in good if t.kind == "gold" and t.swings == 0 and
                         t.age(now) <= MAX_AGE_GOLD and self.is_safe(t.x, t.y, bad, rx, ry)
                         and reachable(t.x, t.y)]
                if golds:
                    g = min(golds, key=lambda t: t.age(now))
                    return Aim(g.x, g.y, g.value, [g.id], g.id)
            ax_, ay_ = kx, ky
            if cape_fresh:  # aim from the cape when we can see it: (+0.03, +0.24) below it
                cx_, cb_ = self.king_cape[0], self.king_cape[1]
                if math.hypot((cx_ - kx) / self.board.ax, (cb_ + 0.244 * self.board.ay - ky)
                              / self.board.ay) < 0.35:
                    ax_ = cx_ + 0.032 * self.board.ax
                    ay_ = cb_ + 0.244 * self.board.ay
            if now - self.king_start > 3.0:
                # a stubborn King: try a little further back / forward on alternate swings
                ay_ += (0.0, -0.12, 0.12)[self.king_swings % 3] * self.board.ay
            if self.is_safe(ax_, ay_, bad, rx, ry) and reachable(ax_, ay_):
                ids = [k.id for k in kings]
                self.chose_king = True
                return Aim(ax_, ay_, VALUES["king"], ids, ids[0] if ids else KING_LOCK)
        good = [t for t in good if t.kind != "king" or t in kings]
        self._trace(tracks, good, now, rx, ry, reachable, swingable, safe, "")

        if self.big:
            return self._sweep(good, now, rx, ry, reachable, swingable)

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
                cover = 1.0 if self.big else p.cover  # the big ring: count its whole area
                under = [u for u in good if dist(ax, ay, *_foot(u)) <= cover and
                         (u is t or swingable(u))]
                if t not in under:
                    continue
                value = sum(PRIORITY[u.kind] for u in under)
                travel = math.hypot(ax - cursor[0], ay - cursor[1]) / p.mouse_speed
                ripe = 1.0 if self.big else ripeness(t.age(now))
                score = value * ripe / (travel + p.swing_time)
                if score > best_score:
                    best_score = score
                    best = Aim(ax, ay, sum(u.value for u in under), [u.id for u in under], t.id)
                if not self.big:
                    break  # the first safe option is the closest to the body; good enough
        return best
