"""Live probe: how does the hammer ring move for RELATIVE mouse movement? No clicks.
Starts a round, then from the ring's current spot sends relative moves of different
sizes/directions and measures how far the ring moved each time.
python -m tools.delta_probe"""
import time

import mss
import numpy as np

from propae_bot import vision, winapi
from tools.live_round import focus


def main():
    h = winapi.find_roblox()
    print("focus", focus(h))
    cl, ct, cw, ch = winapi.client_rect(h)
    with mss.MSS() as s:
        def grab():
            return np.asarray(s.grab({"left": cl, "top": ct, "width": cw, "height": ch}))
        time.sleep(0.5)
        b = None
        t_end = time.time() + 30
        last_try = 0.0
        while time.time() < t_end:
            img = grab()
            b = vision.find_board(img)
            pa, pr = vision.find_play_again(img), vision.find_play_prompt(img)
            if b is not None and vision.quit_visible(img) and pa is None:
                break
            if time.time() - last_try > 3.0:   # start (or retry starting) a round
                last_try = time.time()
                if pa:
                    winapi.mouse_move(cl + pa[0], ct + pa[1]); time.sleep(0.25)
                    winapi.mouse_button(True); time.sleep(0.08); winapi.mouse_button(False)
                elif pr:
                    winapi.key_event("f", False); time.sleep(0.08); winapi.key_event("f", True)
            time.sleep(0.2)
        time.sleep(1.0)
        winapi.mouse_move_rel(5, 5)   # make sure the ring is drawn
        time.sleep(0.2)
        print("board", round(b.cx), round(b.cy), round(b.ax), round(b.ay))

        def ring():
            prev = None
            for _ in range(10):
                time.sleep(0.03)
                r = vision.find_ring(grab(), b)
                if r is not None and prev is not None and abs(r.x - prev.x) < 2 and abs(r.y - prev.y) < 2:
                    return (r.x, r.y)
                prev = r
            return None if prev is None else (prev.x, prev.y)

        # bring the ring near the middle with relative moves (closed loop, a few steps)
        for _ in range(6):
            r = ring()
            if r is None:
                break
            dx, dy = b.cx - r[0], b.cy - r[1]
            if abs(dx) < 15 and abs(dy) < 15:
                break
            winapi.mouse_move_rel(int(dx * 1.5), int(dy * 1.5))
        print("start ring", ring())
        rows = []
        for mx, my in ((0, 100), (0, -100), (0, 200), (0, -200), (100, 0), (-100, 0),
                       (0, 50), (0, -50), (150, 150), (-150, -150)):
            r0 = ring()
            t0 = time.perf_counter()
            winapi.mouse_move_rel(mx, my)
            # when does the ring start moving / settle?
            first = None
            r1 = None
            for _ in range(40):
                rr = vision.find_ring(grab(), b)
                if rr is not None and r0 is not None and first is None and \
                        (abs(rr.x - r0[0]) > 3 or abs(rr.y - r0[1]) > 3):
                    first = time.perf_counter() - t0
                time.sleep(0.005)
                if time.perf_counter() - t0 > 0.25:
                    break
            r1 = ring()
            if r0 and r1:
                rows.append((mx, my, r1[0] - r0[0], r1[1] - r0[1], first))
                print(f"  rel ({mx:5d},{my:5d}) -> ring moved ({r1[0]-r0[0]:+7.1f},{r1[1]-r0[1]:+7.1f})"
                      f"   first moved after {None if first is None else round(first*1000)} ms")
        if not rows:
            print("no measurements")
            return
        a = np.array([r[:4] for r in rows], float)
        xs = a[a[:, 1] == 0]
        ys = a[a[:, 0] == 0]
        if len(xs):
            print("x gain (ring px per mouse unit):", np.round(xs[:, 2] / xs[:, 0], 3))
        if len(ys):
            print("y gain:", np.round(ys[:, 3] / ys[:, 1], 3))


if __name__ == "__main__":
    main()
