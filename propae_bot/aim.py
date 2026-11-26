"""Aiming: where to put the mouse so the hammer ring lands on a target.

The ring sits where the mouse points on the floor, so the mouse goes straight to the
target. The only thing learned is a small constant offset, and only from rock-solid
evidence: the ring was seen standing still (two reads in a row, well after the move) at
a spot clearly different from where it was before the move. Readings taken while the
ring is still travelling are never used - in a live game the ring shows up on screen
50-80 ms after the mouse moves, and learning from those readings (v1.1.0) sent the aim
off to one side.
"""
from __future__ import annotations

import collections

import numpy as np


class AimOffset:
    def __init__(self, keep: int = 15, limit: float = 1.0):
        self.samples: collections.deque = collections.deque(maxlen=keep)
        self.limit = limit   # never trust an offset bigger than this many ring radii
        self.dx = self.dy = 0.0

    def add(self, mouse_x, mouse_y, ring_x, ring_y, rx, ry) -> None:
        """A settled ring position for a known mouse position."""
        self.samples.append(((ring_x - mouse_x) / rx, (ring_y - mouse_y) / ry))
        if len(self.samples) < 5:
            return
        s = np.array(self.samples)
        med = np.median(s, axis=0)
        spread = np.median(np.abs(s - med), axis=0)
        # only shift the aim for a consistent offset; noise stays at zero
        if (spread < 0.25).all() and np.hypot(*med) > 0.15:
            self.dx = float(np.clip(med[0], -self.limit, self.limit))
            self.dy = float(np.clip(med[1], -self.limit, self.limit))
        elif np.hypot(*med) <= 0.15:
            self.dx = self.dy = 0.0

    def mouse_for(self, x, y, rx, ry) -> tuple[float, float]:
        return x - self.dx * rx, y - self.dy * ry

    def ring_for(self, mx, my, rx, ry) -> tuple[float, float]:
        return mx + self.dx * rx, my + self.dy * ry

    @property
    def n(self) -> int:
        return len(self.samples)
