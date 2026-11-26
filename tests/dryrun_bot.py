"""Runs the real Bot loop against a recording in real time, with a fake window and mouse.

The recorded game ignores our clicks, so the recorded hammer ring is painted out and a
fake one is drawn the way the live game does it (measured with tools/probe.py):
  - the cursor is locked to the window centre during a round;
  - the ring sits at a linear function of where the mouse was last sent,
    ring = K * mouse + C, drawn LATENCY seconds after the move.
The test's K and C are deliberately a bit different from the bot's built-in defaults,
so the bot has to learn them. Also checks the state machine, vision speed, indigo
safety and the final score read.
Run: python -m tests.dryrun_bot <video> [start_frame] [seconds]"""
import math
import queue
import sys
import tempfile
import time
from pathlib import Path

import cv2
import numpy as np

from propae_bot import bot as botmod
from propae_bot import config, vision, winapi

LATENCY = 0.055
CLIENT_H = 1017          # the live game area is 1920x1017; recordings have 63 extra rows
K = (0.64, 0.70)         # ring px per relative mouse unit (live measured ~0.68, 0.66)


def main(path, start=0, seconds=82.0):
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS)
    cap.set(cv2.CAP_PROP_POS_FRAMES, start)
    frames = []
    for _ in range(int(seconds * fps)):
        ok, f = cap.read()
        if not ok:
            break
        frames.append(f[:CLIENT_H] if CLIENT_H and f.shape[0] > CLIENT_H else f)
    h, w = frames[0].shape[:2]
    clicks = []
    centre = (w // 2, h // 2)
    t0 = [None]
    alpha = np.full((h, w, 1), 255, np.uint8)
    board = None
    for f in frames[::30]:
        board = board or vision.find_board(f)
    rx = 0.10 * board.ax
    # the game's hidden hammer position: moved by relative mouse movement, kept on the floor
    hammer = [board.cx + 40.0, board.cy + 60.0]
    playing = [vision.quit_visible(f) and vision.find_play_again(f) is None
               for f in frames[::10]]
    # draw our ring at the size the recording shows (so the big-hammer periods after a
    # King hit look big to the bot too)
    sizes = []
    for f in frames[::10]:
        r_ = vision.find_ring(f, board)
        sizes.append(r_.rx if r_ is not None and r_.rx > 0.04 * board.ax
                     else (sizes[-1] if sizes else 0.10 * board.ax))
    trail = [(0.0, hammer[0], hammer[1])]   # (time, x, y) of the hammer after each move

    def ring_pos(lag=LATENCY):
        t = time.perf_counter() - lag
        x, y = trail[0][1], trail[0][2]
        for tt, xx, yy in trail:
            if tt > t:
                break
            x, y = xx, yy
        return x, y

    def idx():
        return min(len(frames) - 1, int((time.perf_counter() - t0[0]) * fps))

    def grab(self, left, top, gw, gh):
        if t0[0] is None:
            t0[0] = time.perf_counter()
        i = idx()
        f = frames[i][top:top + gh, left:left + gw].copy()
        a = f.astype(np.int16)
        green = (a[..., 1] > 150) & (a[..., 2] < 120) & (a[..., 0] < 120) & (a[..., 1] - a[..., 2] > 90)
        f[green] = (12, 10, 10)
        if playing[i // 10]:
            x, y = ring_pos()
            r_ = sizes[i // 10]
            cv2.ellipse(f, (int(x - left), int(y - top)), (int(r_), int(r_ * 0.68)), 0, 0, 360,
                        (40, 225, 40), 5)
        return np.concatenate([f, alpha[top:top + gh, left:left + gw]], 2)

    def move(x, y):  # absolute moves: the cursor is locked, the hammer ignores them
        pass

    def move_rel(dx, dy):
        x, y = hammer[0] + K[0] * dx, hammer[1] + K[1] * dy
        n = board.norm(x, y)
        if n > 0.97:  # the game stops the hammer at the rim
            x = board.cx + (x - board.cx) * 0.97 / n
            y = board.cy + (y - board.cy) * 0.97 / n
        hammer[0], hammer[1] = x, y
        trail.append((time.perf_counter(), x, y))
        if len(trail) > 400:
            del trail[:200]

    def button(down):
        if down:  # the slam lands where the game puts the ring for the current mouse
            clicks.append((idx(), *ring_pos(lag=0.0)))

    class FakeGrabber:  # stands in for the half-size GDI grabber: one frame per "refresh"
        def __init__(self, left, top, w, h, scale):
            self.args = (left, top, w, h)
            self.scale = scale

        def grab(self):
            time.sleep(1 / 75)
            return grab(None, *self.args)[::self.scale, ::self.scale].copy()

        def close(self):
            pass

    config.DIR = Path(tempfile.mkdtemp(prefix='propae_dry_'))  # keep test logs out of APPDATA
    botmod.Bot._grab = grab
    botmod.Bot._make_grabber = lambda self, l, t, w, h, s: FakeGrabber(l, t, w, h, s)
    winapi.find_roblox = lambda: 1
    winapi.client_rect = lambda hwnd: (0, 0, w, h)
    winapi.is_minimized = lambda hwnd: False
    winapi.is_foreground = lambda hwnd: True
    winapi.mouse_move = move
    winapi.mouse_move_rel = move_rel
    winapi.mouse_button = button
    winapi.cursor_pos = lambda: centre   # locked by the game during a round
    winapi.release_all_keys = lambda: None

    q = queue.Queue(maxsize=100000)
    b = botmod.Bot(botmod.BotSettings(goal="1", auto_replay=False, humanize=True), q)
    b.start()
    b.join(timeout=seconds + 5)
    b.stop()
    b.join(timeout=2)
    last = None
    errs = []
    while not q.empty():
        s = q.get()
        if s.log:
            print("LOG", s.log)
        if s.result:
            print("RESULT", s.result)
        if s.swings:
            errs.append(s.aim_error)
        last = s
    print(f"final: status={last.status} rounds={last.games_done} score={last.score} "
          f"hits={last.hits} swings={last.swings} dodged={last.dodged}")
    print(f"true gains {K}   aim error at end: {errs[-1] if errs else 0:.2f} radii")

    on_target = near_bad = 0
    worst = 1e9
    for fi, x, y in clicks:
        ps = vision.find_propaes(frames[fi], board)
        good = [p for p in ps if p.kind != "indigo"]
        if any(math.hypot((x - p.x) / rx, (y - p.y) / (0.68 * rx)) < 1.0 for p in good):
            on_target += 1
        for p in ps:
            if p.kind == "indigo":
                d = math.hypot((x - p.x) / rx, (y - p.y) / (0.68 * rx))
                worst = min(worst, d)
                near_bad += d < 1.0
    n = len(clicks)
    print(f"clicks: {n} ({n / max(1, seconds - 2):.1f}/s)  on a Propae: {on_target} "
          f"({100 * on_target / max(1, n):.0f}%)  nearest indigo: {worst:.2f} radii  "
          f"clicks within 1 radius of an indigo: {near_bad}")


if __name__ == "__main__":
    a = sys.argv
    main(a[1], int(a[2]) if len(a) > 2 else 0, float(a[3]) if len(a) > 3 else 82.0)
