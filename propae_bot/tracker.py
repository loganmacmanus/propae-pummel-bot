"""Follow each Propae from frame to frame so we know how long it has been up, keep its
kind stable (majority vote) and remember which ones we already swung at."""
from __future__ import annotations

import collections
from dataclasses import dataclass, field

from .vision import VALUES, Board, Propae


@dataclass
class Track:
    id: int
    x: float
    y: float
    first: float
    last: float
    area: float
    top: float
    bottom: float
    left: float
    right: float
    seen: int = 1
    votes: collections.Counter = field(default_factory=collections.Counter)
    swung_at: float = 0.0  # last time we clicked on it
    covered: bool = False  # the ring was on it at that click
    first_swing: float = 0.0
    swings: int = 0

    @property
    def kind(self) -> str:
        v = self.votes
        # one confident "indigo" (-200) look is enough to stay away from it
        if v.get("indigo", 0) >= max(1, 0.25 * sum(v.values())):
            return "indigo"
        if v.get("king", 0):
            return "king"
        return v.most_common(1)[0][0]

    @property
    def value(self) -> int:
        return VALUES[self.kind]

    def age(self, now: float) -> float:
        return now - self.first


class Tracker:
    def __init__(self, board: Board, grace: float = 0.22):
        self.board = board
        self.grace = grace            # keep a track this long when it's hidden (hammer)
        self.match = 0.11 * board.ax  # max jump between frames
        self.tracks: list[Track] = []
        self.finished: list[Track] = []
        self._next = 1

    def update(self, ps: list[Propae], now: float) -> list[Track]:
        pairs = []
        for i, t in enumerate(self.tracks):
            for j, p in enumerate(ps):
                d = ((t.x - p.x) ** 2 + (t.y - p.y) ** 2) ** 0.5
                # bodies grow upward as they rise, so compare bottoms too
                d = min(d, abs(t.bottom - p.bottom) + abs((t.left + t.right) / 2 - (p.left + p.right) / 2))
                if d <= self.match:
                    pen = 0 if p.kind == t.kind else 0.3 * self.match
                    pairs.append((d + pen, i, j))
        pairs.sort()
        used_t, used_p = set(), set()
        for _, i, j in pairs:
            if i in used_t or j in used_p:
                continue
            used_t.add(i)
            used_p.add(j)
            t, p = self.tracks[i], ps[j]
            t.x, t.y = p.x, p.y
            t.top, t.bottom, t.left, t.right = p.top, p.bottom, p.left, p.right
            t.area = p.area
            t.last = now
            t.seen += 1
            t.votes[p.kind] += 1
        for j, p in enumerate(ps):
            if j in used_p:
                continue
            t = Track(self._next, p.x, p.y, now, now, p.area, p.top, p.bottom, p.left, p.right)
            t.votes[p.kind] += 1
            self._next += 1
            self.tracks.append(t)
        keep = []
        for t in self.tracks:
            if now - t.last > self.grace:
                self.finished.append(t)
            else:
                keep.append(t)
        self.tracks = keep
        if len(self.finished) > 2000:
            self.finished = self.finished[-1000:]
        return [t for t in self.tracks if t.last == now]
