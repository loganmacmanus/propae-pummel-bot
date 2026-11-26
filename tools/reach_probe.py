"""Live probe: can the hammer reach the far (top) edge of the board? No clicks.
Starts a round (F / Play Again), then moves the mouse to the top of the window and
nudges it further up with relative movements, reading where the ring lands each time.
python -m tools.reach_probe"""
import time

import mss
import numpy as np

from propae_bot import vision, winapi
from tools.live_round import focus


def main():
    h = winapi.find_roblox()
    print("focus", focus(h))
    rect = winapi.client_rect(h)
    cl, ct, cw, ch = rect
    with mss.MSS() as s:
        def grab():
            return np.asarray(s.grab({"left": cl, "top": ct, "width": cw, "height": ch}))
        img = grab()
        pa, pr = vision.find_play_again(img), vision.find_play_prompt(img)
        if pa:
            winapi.mouse_move(cl + pa[0], ct + pa[1]); time.sleep(0.15)
            winapi.mouse_button(True); time.sleep(0.06); winapi.mouse_button(False)
        elif pr:
            winapi.key_event("f", False); time.sleep(0.08); winapi.key_event("f", True)
        t_end = time.time() + 20
        b = None
        while time.time() < t_end:
            img = grab()
            b = vision.find_board(img)
            if b is not None and vision.quit_visible(img) and vision.find_play_again(img) is None:
                break
            time.sleep(0.2)
        time.sleep(1.0)
        print("board top edge y =", round(b.cy - b.ay), " centre", round(b.cy))

        def ring(label):
            time.sleep(0.12)
            r = vision.find_ring(grab(), b)
            print(f"  {label:34s} cursor={winapi.cursor_pos()}  ring={None if r is None else (round(r.x), round(r.y))}")
            return r

        winapi.mouse_move(cl + cw // 2, ct + ch // 2)
        ring("absolute: window centre")
        winapi.mouse_move(cl + cw // 2, ct + 8)
        ring("absolute: top of window (y=8)")
        for i in range(6):
            winapi.mouse_move_rel(0, -40)
            ring(f"relative nudge up x{i + 1} (-40 each)")
        for i in range(3):
            winapi.mouse_move_rel(0, 60)
            ring(f"relative nudge down x{i + 1} (+60 each)")
        winapi.mouse_move(cl + cw // 2, ct + ch // 2)
        ring("absolute: window centre again")


if __name__ == "__main__":
    main()
