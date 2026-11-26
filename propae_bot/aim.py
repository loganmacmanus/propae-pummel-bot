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
