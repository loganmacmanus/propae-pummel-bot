"""Where to put the mouse so the hammer ring lands on a target.

Measured live (tools/probe.py, 1920x1017 game area): during a round Propae Pummel locks
the cursor to the middle of the window, and the ring lands at a fixed linear function of
where the mouse was sent:

    ring_x = 0.647 * mouse_x + 322      ring_y = 0.636 * mouse_y + 362   (client px)

accurate to 1-2 px, independent of history (only the last mouse position counts). The
ring jumps there in one step about 50-55 ms after the move.

So the mouse goes to the inverse of that mapping. The mapping is stored relative to the
window centre and the board, so it starts out right at other window sizes, and it is
refined from settled ring readings: the ring was seen in the same spot twice, at least
60 ms after the last move, and it had moved away from where it was before the move.
A later live round showed the whole mapping ~100 px away from the probe's and creeping
during the round, so the offset tracks the most recent swings.
"""
from __future__ import annotations

import collections

import numpy as np

# Measured: slope per axis, and where the ring sits when the mouse is at the window
# centre, as an offset from the board centre in board half-widths/heights.
K_DEFAULT = (0.647, 0.636)
CENTRE_OFFSET = (-0.035, 0.136)
SETTLE = 0.062  # seconds from a mouse move until the ring is drawn at its new spot
RECENT = 8       # the offset follows the last this-many settled swings


class HammerMap:
    def __init__(self, keep: int = 30):
        self.samples: collections.deque = collections.deque(maxlen=keep)
        self.kx, self.ky = K_DEFAULT
        self.cx = self.cy = None  # ring position for a mouse at x=0 / y=0 (client px)
        self.size = None

    def reset_for(self, client_w: int, client_h: int, board_cx: float, board_cy: float,
                  board_ax: float, board_ay: float) -> None:
        """Default mapping for this window/board (keeps learned slopes if same window)."""
        if self.size != (client_w, client_h):
            self.samples.clear()
            self.kx, self.ky = K_DEFAULT
        self.size = (client_w, client_h)
        wx, wy = client_w / 2, client_h / 2
        rx0 = board_cx + CENTRE_OFFSET[0] * board_ax
        ry0 = board_cy + CENTRE_OFFSET[1] * board_ay
        if not self.samples:
            self.cx = rx0 - self.kx * wx
            self.cy = ry0 - self.ky * wy

    def add(self, mouse_x, mouse_y, ring_x, ring_y) -> None:
        """A settled ring position for a known mouse position (client px).

        Live, the whole mapping shifts between rounds (~100 px) and creeps during a round
        (the camera moves a little), while the slopes stay put. So the slopes come from
        all recent samples and the offset from the last few only."""
        self.samples.append((mouse_x, mouse_y, ring_x, ring_y))
        s = np.array(self.samples, dtype=np.float64)
        mx, my, rx, ry = s.T
        if len(s) >= 8 and np.ptp(mx) > 150 and np.ptp(my) > 100:
            for m, r, axis in ((mx, rx, "x"), (my, ry, "y")):
                k, _ = np.polyfit(m, r, 1)
                if 0.45 <= k <= 1.0:
                    if axis == "x":
                        self.kx = 0.7 * self.kx + 0.3 * float(k)
                    else:
                        self.ky = 0.7 * self.ky + 0.3 * float(k)
        recent = s[-RECENT:]
        self.cx = float(np.median(recent[:, 2] - self.kx * recent[:, 0]))
        self.cy = float(np.median(recent[:, 3] - self.ky * recent[:, 1]))

    def ring_for(self, mouse_x, mouse_y) -> tuple[float, float]:
        return self.kx * mouse_x + self.cx, self.ky * mouse_y + self.cy

    def mouse_for(self, ring_x, ring_y) -> tuple[float, float]:
        return (ring_x - self.cx) / self.kx, (ring_y - self.cy) / self.ky

    @property
    def n(self) -> int:
        return len(self.samples)


class RelativeAim:
    """How the game really moves the hammer (measured with tools/delta_probe.py and
    tools/reach_probe.py): it ignores where the cursor is (it's locked to the window
    centre) and moves the hammer by the raw mouse MOVEMENT, about 0.66-0.69 screen px per
    mouse unit, ~53 ms later, and stops it at the board's rim. So the bot does what a
    hand does: it keeps an estimate of where the hammer is, nudges the mouse by the
    distance to the target, and corrects the estimate whenever it sees the ring standing
    still. Coordinates are capture px.

    Perspective: the floor is seen at an angle, so a mouse unit moves the ring fewer
    screen px at the far (top) side than at the near side. The gains are therefore
    learned as straight lines in screen y from the bot's own observed moves."""

    def __init__(self, board_cy: float = 0.0, board_ay: float = 1.0):
        self.cy, self.ay = board_cy, board_ay
        self.kx0, self.ky0 = 0.68, 0.66      # gains at the board's centre line
        self.sx = self.sy = 0.0              # change of gain per board half-height
        self.samples: list = []              # (ny_mid, axis, gain)
        self.pos = None          # estimated ring position
        self.moved_at = -1e9     # perf time of the last nudge
        self.last_move = None    # (mouse dx, mouse dy) of the last nudge
        self.moved_from = None   # estimate before the last nudge
        self.errors: list = []   # px between estimate and sighting (for logs)

    def known(self) -> bool:
        return self.pos is not None

    def gains(self, y: float) -> tuple[float, float]:
        ny = (y - self.cy) / self.ay
        kx = min(1.2, max(0.3, self.kx0 + self.sx * ny))
        ky = min(1.2, max(0.3, self.ky0 + self.sy * ny))
        return kx, ky

    def nudge_for(self, tx: float, ty: float) -> tuple[int, int]:
        kx, ky = self.gains(0.5 * (self.pos[1] + ty))   # gain along the middle of the move
        return int(round((tx - self.pos[0]) / kx)), int(round((ty - self.pos[1]) / ky))

    def moved(self, tx: float, ty: float, mdx: int, mdy: int, now: float) -> None:
        self.moved_from = self.pos
        self.last_move = (mdx, mdy)
        self.pos = (tx, ty)
        self.moved_at = now

    def _refit(self) -> None:
        for axis in ("x", "y"):
            pts = [(n, g) for n, a_, g in self.samples[-60:] if a_ == axis]
            if len(pts) < 6:
                continue
            ns = np.array([q[0] for q in pts])
            gs = np.array([q[1] for q in pts])
            if np.ptp(ns) < 0.4:
                med = float(np.median(gs))
                if axis == "x":
                    self.kx0 = med
                else:
                    self.ky0 = med
                continue
            slope, icpt = np.polyfit(ns, gs, 1)
            res = gs - (slope * ns + icpt)
            ok = np.abs(res) <= max(0.03, 2.5 * np.median(np.abs(res)))
            if ok.sum() >= 5:
                slope, icpt = np.polyfit(ns[ok], gs[ok], 1)
            if axis == "x":
                self.kx0, self.sx = float(icpt), float(np.clip(slope, -0.4, 0.4))
            else:
                self.ky0, self.sy = float(icpt), float(np.clip(slope, -0.4, 0.4))

    def observe(self, rx: float, ry: float, seen_at: float, near_rim: bool = False) -> float | None:
        """A ring sighting. Used only if it was taken well after the last nudge (the ring
        shows up ~53 ms late). Returns how far off the estimate was, in px."""
        if seen_at - self.moved_at < 0.085:
            return None
        if self.pos is None:
            self.pos = (rx, ry)
            return 0.0
        err = ((rx - self.pos[0]) ** 2 + (ry - self.pos[1]) ** 2) ** 0.5
        if self.moved_from is not None and self.last_move is not None and not near_rim:
            mdx, mdy = self.last_move
            ny = ((self.moved_from[1] + ry) / 2 - self.cy) / self.ay
            if abs(mdx) > 50:
                g = (rx - self.moved_from[0]) / mdx
                if 0.3 < g < 1.2:
                    self.samples.append((ny, "x", g))
            if abs(mdy) > 50:
                g = (ry - self.moved_from[1]) / mdy
                if 0.3 < g < 1.2:
                    self.samples.append((ny, "y", g))
            self._refit()
            self.errors.append(round(err, 1))
        self.moved_from = None
        self.pos = (rx, ry)
        return err
