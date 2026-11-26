"""Runs the real Bot loop against a recording in real time, with a fake window and mouse.

The recorded game ignores our clicks, so the recorded hammer ring is painted out and a
fake ring is drawn where our mouse put it LATENCY seconds ago (a live game shows the
ring 50-80 ms after the mouse moves), shifted by a small OFFSET. That exercises the
aiming: the bot must wait for the ring to arrive and may learn the offset. Also checks the state machine, vision speed, indigo safety and the score read.
Run: python -m tests.dryrun_bot <video> [start_frame] [seconds]"""
import math
import queue
import sys
import time

import cv2
import numpy as np

import tempfile
from pathlib import Path

from propae_bot import bot as botmod
from propae_bot import config
from propae_bot import vision, winapi

OFFSET = (14.0, -9.0)    # ring = mouse (LATENCY ago) + OFFSET, client pixels
LATENCY = 0.07
# OBS stretches Roblox's 1920x1017 game area to 1920x1080; undo that so the bot sees the
# same shape it sees live.
LIVE_HEIGHT = 1017


def main(path, start=0, seconds=82.0):
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS)
    cap.set(cv2.CAP_PROP_POS_FRAMES, start)
    frames = []
    for _ in range(int(seconds * fps)):
        ok, f = cap.read()
        if not ok:
            break
        if LIVE_HEIGHT and f.shape[0] == 1080:
            f = cv2.resize(f, (f.shape[1], LIVE_HEIGHT), interpolation=cv2.INTER_AREA)
        frames.append(f)
    h, w = frames[0].shape[:2]
    clicks = []
    cursor = [w / 2, h / 2]
    t0 = [None]
    alpha = np.full((h, w, 1), 255, np.uint8)
    board = None
    for f in frames[::30]:
        board = board or vision.find_board(f)
    rx = 0.10 * board.ax

    trail = [(0.0, cursor[0], cursor[1])]   # (time, x, y) of every mouse move

    def ring_pos(lag=LATENCY):
        t = time.perf_counter() - lag
        x, y = trail[0][1], trail[0][2]
        for tt, xx, yy in trail:
            if tt > t:
                break
            x, y = xx, yy
        return x + OFFSET[0], y + OFFSET[1]

    def idx():
        return min(len(frames) - 1, int((time.perf_counter() - t0[0]) * fps))

    # is a round running in this frame? (precomputed every 10 frames: it changes rarely)
    playing = [vision.quit_visible(f) and vision.find_play_again(f) is None
               for f in frames[::10]]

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
            cv2.ellipse(f, (int(x - left), int(y - top)), (int(rx), int(rx * 0.68)), 0, 0, 360,
                        (40, 225, 40), 5)
        return np.concatenate([f, alpha[top:top + gh, left:left + gw]], 2)

    def move(x, y):
        cursor[0], cursor[1] = x, y
        trail.append((time.perf_counter(), x, y))
        if len(trail) > 400:
            del trail[:200]

    def button(down):
        if down:  # the slam lands where the mouse points now
            clicks.append((idx(), *ring_pos(lag=0.0)))

    config.DIR = Path(tempfile.mkdtemp(prefix='propae_dry_'))  # keep test logs out of APPDATA
    botmod.Bot._grab = grab
    winapi.find_roblox = lambda: 1
    winapi.client_rect = lambda hwnd: (0, 0, w, h)
    winapi.is_minimized = lambda hwnd: False
    winapi.is_foreground = lambda hwnd: True
    winapi.mouse_move = move
    winapi.mouse_button = button
    winapi.cursor_pos = lambda: (int(cursor[0]), int(cursor[1]))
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
          f"swings={last.swings} dodged={last.dodged}")
    cal = b.cal
    print(f"learned offset: ({cal.dx * rx:.1f}, {cal.dy * rx * 0.68:.1f}) px "
          f"(true {OFFSET})   aim error at end: {errs[-1] if errs else 0:.2f} radii")

    # Did clicks land on Propaes, and never near an indigo?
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
