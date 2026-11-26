"""Human-like timing and mouse movement.

Two kinds of mouse moves:
- `flick` + `click`: a quick, slightly curved move and a click for hitting Propaes. A
  Propae is only up for about a second, so this has to be fast even in human mode.
- `move_and_click`: the slower, natural move used for the Play Again button.
"""
from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass

from . import winapi


@dataclass
class HumanProfile:
    enabled: bool = True
    flick_speed: tuple[float, float] = (7000.0, 11000.0)  # px/s for swings
    flick_min: float = 0.012        # shortest swing move, seconds
    aim_jitter: float = 0.10        # aim spread, in hammer-ring radii
    settle: tuple[float, float] = (0.030, 0.055)   # pause on target before clicking
    hold: tuple[float, float] = (0.012, 0.025)     # mouse button hold
    gap: tuple[float, float] = (0.0, 0.0)          # extra pause after a swing
    skip_low: float = 0.04          # sometimes ignore a +100 like people do
    break_every: tuple[int, int] = (6, 10)         # games between longer breaks
    break_secs: tuple[float, float] = (6.0, 15.0)
    between_games: tuple[float, float] = (0.4, 1.2)


class Humanizer:
    def __init__(self, profile: HumanProfile, rng: random.Random | None = None):
        self.p = profile
        self.rng = rng or random.Random()
        self._games_until_break = self.rng.randint(*profile.break_every)

    # ------------------------------------------------------------------ swings
    def jitter(self, x: float, y: float, rx: float, ry: float) -> tuple[float, float]:
        if not self.p.enabled:
            return x, y
        j = self.p.aim_jitter
        return x + self.rng.gauss(0, j * rx), y + self.rng.gauss(0, j * ry)

    def skip(self, value: int) -> bool:
        return self.p.enabled and value <= 100 and self.rng.random() < self.p.skip_low

    def flick(self, x: float, y: float, start=None, should_stop=lambda: False) -> bool:
        """Quick move to (x, y) in screen pixels, from `start` (the game locks the real
        cursor to the window centre, so the caller passes where it last sent the mouse).
        Returns False if interrupted."""
        sx, sy = start if start is not None else winapi.cursor_pos()
        dist = math.hypot(x - sx, y - sy)
        if self.p.enabled and dist > 4:
            dur = max(self.p.flick_min, dist / self.rng.uniform(*self.p.flick_speed))
            mx, my = (sx + x) / 2, (sy + y) / 2
            nx, ny = -(y - sy), (x - sx)
            norm = math.hypot(nx, ny) or 1
            bend = self.rng.uniform(-0.10, 0.10) * dist
            cx, cy = mx + nx / norm * bend, my + ny / norm * bend
            steps = max(4, int(dur * 240))
            t0 = time.perf_counter()
            for i in range(1, steps + 1):
                if should_stop():
                    return False
                u = i / steps
                e = u * u * (3 - 2 * u)  # ease in-out
                px = (1 - e) ** 2 * sx + 2 * (1 - e) * e * cx + e * e * x
                py = (1 - e) ** 2 * sy + 2 * (1 - e) * e * cy + e * e * y
                winapi.mouse_move(px, py)
                winapi.precise_sleep_until(t0 + dur * u)
        else:
            winapi.mouse_move(x, y)
        return True

    def flick_rel(self, dx: int, dy: int, should_stop=lambda: False) -> bool:
        """Relative mouse movement of (dx, dy) units, spread over a short eased flick in
        human mode (the game moves the hammer by raw mouse movement). The steps add up
        to exactly (dx, dy)."""
        dist = math.hypot(dx, dy)
        if not self.p.enabled or dist < 6:
            winapi.mouse_move_rel(dx, dy)
            return True
        dur = max(self.p.flick_min, dist / self.rng.uniform(*self.p.flick_speed))
        steps = max(2, min(8, int(dur * 240)))
        t0 = time.perf_counter()
        sent_x = sent_y = 0
        for i in range(1, steps + 1):
            if should_stop():
                return False
            u = i / steps
            e = u * u * (3 - 2 * u)
            tx, ty = int(round(dx * e)), int(round(dy * e))
            winapi.mouse_move_rel(tx - sent_x, ty - sent_y)
            sent_x, sent_y = tx, ty
            winapi.precise_sleep_until(t0 + dur * u)
        return True

    def settle(self) -> float:
        """Pause on target before clicking (the hammer needs ~2 frames to catch up)."""
        return self.rng.uniform(*self.p.settle) if self.p.enabled else 0.012

    def click(self) -> None:
        winapi.mouse_button(True)
        hold = self.rng.uniform(*self.p.hold) if self.p.enabled else 0.025
        winapi.precise_sleep_until(time.perf_counter() + hold)
        winapi.mouse_button(False)

    def after_swing(self) -> float:
        return self.rng.uniform(*self.p.gap) if self.p.enabled else 0.0

    # ------------------------------------------------------------------ between games
    def pause_between_games(self) -> float:
        if not self.p.enabled:
            return 1.0
        self._games_until_break -= 1
        if self._games_until_break <= 0:
            self._games_until_break = self.rng.randint(*self.p.break_every)
            return self.rng.uniform(*self.p.break_secs)
        return self.rng.uniform(*self.p.between_games)

    # ------------------------------------------------------------------ buttons
    def move_and_click(self, x: int, y: int, should_stop=lambda: False) -> bool:
        """Curved, eased mouse path with a little overshoot, then a click.
        Returns False if interrupted."""
        sx, sy = winapi.cursor_pos()
        tx = x + self.rng.gauss(0, 3)
        ty = y + self.rng.gauss(0, 3)
        dist = math.hypot(tx - sx, ty - sy)
        if self.p.enabled:
            dur = min(0.9, 0.18 + dist / self.rng.uniform(1400, 2400))
            mx, my = (sx + tx) / 2, (sy + ty) / 2
            nx, ny = -(ty - sy), (tx - sx)
            norm = math.hypot(nx, ny) or 1
            bend = self.rng.uniform(-0.18, 0.18) * dist
            cx, cy = mx + nx / norm * bend, my + ny / norm * bend
            over = self.rng.uniform(0.0, 0.04)
            steps = max(12, int(dur * 120))
            t0 = time.perf_counter()
            for i in range(1, steps + 1):
                if should_stop():
                    return False
                u = i / steps
                if u < 0.85:  # ease in-out to slightly past the target...
                    k = u / 0.85
                    e = k * k * (3 - 2 * k) * (1 + over)
                else:         # ...then settle back onto it
                    e = 1 + over * (1 - (u - 0.85) / 0.15)
                px = (1 - e) ** 2 * sx + 2 * (1 - e) * e * cx + e * e * tx
                py = (1 - e) ** 2 * sy + 2 * (1 - e) * e * cy + e * e * ty
                winapi.mouse_move(px, py)
                winapi.precise_sleep_until(t0 + dur * u)
            time.sleep(self.rng.uniform(0.06, 0.18))
        winapi.mouse_move(tx, ty)
        time.sleep(0.03)
        winapi.mouse_button(True)
        time.sleep(self.rng.uniform(0.055, 0.13) if self.p.enabled else 0.05)
        winapi.mouse_button(False)
        return True
