"""Closed-loop aiming.

Where the hammer ring lands for a given mouse position depends on things we can't see
from inside the app (window borders, Windows display scaling, how Roblox maps the mouse
onto the floor). So after every move we look at where the green ring actually went and
learn the mapping: ring = k * mouse + c, per axis, fitted to recent moves. To put the
ring on a target we invert that. Until there are enough moves, k = 1 and c is the median
offset seen so far.
"""
from __future__ import annotations

import collections

import numpy as np


class AimCalibration:
    def __init__(self, keep: int = 40):
        self.samples: collections.deque = collections.deque(maxlen=keep)
        self.kx = self.ky = 1.0
        self.cx = self.cy = 0.0

    def add(self, mouse_x: float, mouse_y: float, ring_x: float, ring_y: float) -> None:
        self.samples.append((mouse_x, mouse_y, ring_x, ring_y))
        self._fit()

    def _fit(self) -> None:
        s = np.array(self.samples, dtype=np.float64)
        mx, my, rx, ry = s[:, 0], s[:, 1], s[:, 2], s[:, 3]
        if len(s) < 6 or np.ptp(mx) < 80 or np.ptp(my) < 60:
            self.kx = self.ky = 1.0
            self.cx = float(np.median(rx - mx))
            self.cy = float(np.median(ry - my))
            return
        for m, r, axis in ((mx, rx, "x"), (my, ry, "y")):
            k, c = np.polyfit(m, r, 1)
            res = r - (k * m + c)
            ok = np.abs(res) <= max(4.0, 2.5 * np.median(np.abs(res)))  # drop outliers
            if ok.sum() >= 4:
                k, c = np.polyfit(m[ok], r[ok], 1)
            k = float(np.clip(k, 0.6, 1.6))
            if axis == "x":
                self.kx, self.cx = k, float(c)
            else:
                self.ky, self.cy = k, float(c)

    def mouse_for(self, ring_x: float, ring_y: float) -> tuple[float, float]:
        """Mouse position (same coordinates as the samples) that puts the ring here."""
        return (ring_x - self.cx) / self.kx, (ring_y - self.cy) / self.ky

    @property
    def n(self) -> int:
        return len(self.samples)

    def ring_for(self, mouse_x: float, mouse_y: float) -> tuple[float, float]:
        """Where the ring should be for this mouse position."""
        return self.kx * mouse_x + self.cx, self.ky * mouse_y + self.cy
