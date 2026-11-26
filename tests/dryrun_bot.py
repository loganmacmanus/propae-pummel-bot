"""Runs the real Bot loop against a recording in real time, with a fake window and mouse.
The recorded game obviously ignores our clicks; the point is to exercise the whole loop
(state machine, vision speed, target choice, indigo safety, final score read) end to end.
Run: python -m tests.dryrun_bot <video> [start_frame] [seconds]"""
import math
import queue
import sys
import time

import cv2
import numpy as np

from propae_bot import bot as botmod
from propae_bot import vision, winapi


def main(path, start=0, seconds=82.0):
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS)
    cap.set(cv2.CAP_PROP_POS_FRAMES, start)
    frames = []
    for _ in range(int(seconds * fps)):
        ok, f = cap.read()
        if not ok:
            break
        frames.append(f)
    h, w = frames[0].shape[:2]
    clicks = []
    cursor = [w / 2, h / 2]
    t0 = [None]
    alpha = np.full((h, w, 1), 255, np.uint8)

    def idx():
        return min(len(frames) - 1, int((time.perf_counter() - t0[0]) * fps))

    def grab(self, left, top, gw, gh):
        if t0[0] is None:
            t0[0] = time.perf_counter()
        f = frames[idx()]
        return np.concatenate([f[top:top + gh, left:left + gw], alpha[top:top + gh, left:left + gw]], 2)

    def move(x, y):
        cursor[0], cursor[1] = x, y

    def button(down):
        if down:
            clicks.append((idx(), cursor[0], cursor[1]))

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
    while not q.empty():
        s = q.get()
        if s.log:
            print("LOG", s.log)
        if s.result:
            print("RESULT", s.result)
        last = s
    print(f"final: status={last.status} games_done={last.games_done} score={last.score} "
          f"hits={last.hits} swings={last.swings} dodged={last.dodged}")

    # Safety audit: for every click, how close was the nearest indigo in that frame?
    board = vision.find_board(frames[120 - start] if start < 120 else frames[0])
    worst = 1e9
    close = 0
    for fi, x, y in clicks:
        ps = vision.find_propaes(frames[fi], board)
        for p in ps:
            if p.kind == "indigo":
                d = math.hypot((x - p.x) / (0.10 * board.ax), (y - p.y) / (0.10 * board.ay))
                worst = min(worst, d)
                if d < 1.0:
                    close += 1
    print(f"clicks: {len(clicks)}  ({len(clicks) / max(1, seconds - 2):.1f}/s)  "
          f"nearest indigo: {worst:.2f} ring radii  clicks within 1 radius of an indigo: {close}")


if __name__ == "__main__":
    a = sys.argv
    main(a[1], int(a[2]) if len(a) > 2 else 0, float(a[3]) if len(a) > 3 else 82.0)
