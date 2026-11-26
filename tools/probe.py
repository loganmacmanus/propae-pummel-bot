"""Live probe: how does the hammer ring respond to the mouse? (no clicks, ever)

Waits for a Propae Pummel round to be on screen with Roblox focused, then:
  1. jumps the mouse to a grid of points on the floor and, for 400 ms after each jump,
     records where Windows says the cursor is and where the green ring is drawn;
  2. repeats a few jumps as slow, smooth moves.
Writes everything to %APPDATA%\\PropaeBot\\probe.json and prints a summary.
Run:  python -m tools.probe        (then press E at a machine within 5 minutes)
F8 aborts.
"""
import json
import math
import time

import mss
import numpy as np

from propae_bot import config, vision, winapi


def grab(sct, x, y, w, h):
    return np.asarray(sct.grab({"left": x, "top": y, "width": w, "height": h}))


def main():
    out = {"jumps": [], "smooth": []}
    with mss.MSS() as sct:
        print("Waiting for a round (board + Quit button) with Roblox focused... F8 aborts.")
        t_end = time.time() + 300
        while time.time() < t_end:
            if winapi.key_down_now(winapi.VK_F8):
                print("aborted")
                return
            hwnd = winapi.find_roblox()
            rect = winapi.client_rect(hwnd) if hwnd else None
            if rect and winapi.is_foreground(hwnd):
                img = grab(sct, *rect)
                b = vision.find_board(img)
                if b is not None and vision.quit_visible(img) and vision.find_play_again(img) is None:
                    break
            time.sleep(0.2)
        else:
            print("No round seen in 5 minutes.")
            return
        cl, ct, cw, ch = rect
        out["rect"] = rect
        out["board"] = [b.cx, b.cy, b.ax, b.ay]
        print("Round found. Probing for ~25 s; leave the mouse alone.")
        time.sleep(1.0)

        def ring_now():
            img = grab(sct, cl, ct, cw, ch)
            r = vision.find_ring(img, b)
            return None if r is None else (round(r.x, 1), round(r.y, 1), round(r.rx, 1))

        pts = []
        for ny in (-0.55, -0.2, 0.15, 0.5):
            for nx in (-0.6, -0.2, 0.2, 0.6):
                pts.append((nx, ny))
        pts += [(0, 0), (-0.8, 0.1), (0.8, 0.1), (0, -0.75), (0, 0.75), (0, 0)]
        for nx, ny in pts:
            if winapi.key_down_now(winapi.VK_F8) or not winapi.is_foreground(hwnd):
                print("stopped (F8 or Roblox lost focus)")
                break
            tx, ty = b.cx + nx * b.ax, b.cy + ny * b.ay
            before = winapi.cursor_pos()
            r0 = ring_now()
            t0 = time.perf_counter()
            winapi.mouse_move(cl + tx, ct + ty)
            rec = []
            while time.perf_counter() - t0 < 0.4:
                c = winapi.cursor_pos()
                r = ring_now()
                rec.append((round(1000 * (time.perf_counter() - t0)), c[0] - cl, c[1] - ct, r))
                time.sleep(0.005)
            out["jumps"].append({"target": [round(tx), round(ty)], "n": [nx, ny],
                                 "cursor_before": [before[0] - cl, before[1] - ct],
                                 "ring_before": r0, "rec": rec})
            time.sleep(0.15)
        # smooth moves: 150 ms glides between a few points
        for (ax_, ay_), (bx_, by_) in (((-0.5, 0.3), (0.5, -0.3)), ((0.5, -0.3), (-0.4, -0.5)),
                                       ((-0.4, -0.5), (0.3, 0.5))):
            if winapi.key_down_now(winapi.VK_F8) or not winapi.is_foreground(hwnd):
                break
            x0, y0 = b.cx + ax_ * b.ax, b.cy + ay_ * b.ay
            x1, y1 = b.cx + bx_ * b.ax, b.cy + by_ * b.ay
            winapi.mouse_move(cl + x0, ct + y0)
            time.sleep(0.3)
            t0 = time.perf_counter()
            rec = []
            while True:
                u = min(1.0, (time.perf_counter() - t0) / 0.15)
                winapi.mouse_move(cl + x0 + (x1 - x0) * u, ct + y0 + (y1 - y0) * u)
                c = winapi.cursor_pos()
                rec.append((round(1000 * (time.perf_counter() - t0)), c[0] - cl, c[1] - ct,
                            ring_now()))
                if time.perf_counter() - t0 > 0.55:
                    break
                time.sleep(0.004)
            out["smooth"].append({"from": [round(x0), round(y0)], "to": [round(x1), round(y1)],
                                  "rec": rec})
    config.DIR.mkdir(parents=True, exist_ok=True)
    path = config.DIR / "probe.json"
    path.write_text(json.dumps(out), encoding="utf-8")
    print("saved", path)

    # summary
    for j in out["jumps"]:
        tx, ty = j["target"]
        rec = j["rec"]
        cur_end = rec[-1][1:3]
        rings = [(t, r) for t, _, _, r in rec if r]
        if not rings:
            print(f"target {tx},{ty}: ring never seen; cursor ended at {cur_end}")
            continue
        last = rings[-1][1]
        arrive = next((t for t, r in rings if math.hypot(r[0] - tx, r[1] - ty) < 0.3 * r[2]), None)
        print(f"target {tx:5},{ty:5}  cursor end {cur_end}  ring end ({last[0]:.0f},{last[1]:.0f}) "
              f"off ({last[0] - tx:+.0f},{last[1] - ty:+.0f})  arrived at {arrive} ms")


if __name__ == "__main__":
    main()
