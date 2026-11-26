"""Live probe: how fast can the hammer slam? (one round, no scoring)

Waits for a round, parks the hammer on a fixed spot, then clicks in set patterns while
recording the area around the hammer at full speed:
  - 3 single clicks, 1 s apart (how long one slam takes)
  - pairs of clicks 0.10 / 0.20 / 0.30 / 0.40 / 0.55 s apart (is a 2nd click ignored?)
  - 1.5 s of clicks every 0.1 s (what does spamming give?)
Saves frames (grey, half size) + click times to %APPDATA%\\PropaeBot\\slam_probe.npz.
Run: python -m tools.slam_probe        F8 aborts.
"""
import time

import mss
import numpy as np

from propae_bot import config, vision, winapi


def main():
    with mss.MSS() as sct:
        def grab(x, y, w, h):
            return np.asarray(sct.grab({"left": x, "top": y, "width": w, "height": h}))

        print("Waiting for a round with Roblox focused (F8 aborts)...")
        t_end = time.time() + 300
        hwnd = rect = b = None
        while time.time() < t_end:
            if winapi.key_down_now(winapi.VK_F8):
                return
            hwnd = winapi.find_roblox()
            rect = winapi.client_rect(hwnd) if hwnd else None
            if rect and winapi.is_foreground(hwnd):
                img = grab(*rect)
                b = vision.find_board(img)
                if b is not None and vision.quit_visible(img) and vision.find_play_again(img) is None:
                    break
            time.sleep(0.2)
        else:
            print("no round")
            return
        cl, ct, cw, ch = rect
        # park the mouse a little below the window centre; find where the ring sits
        mx, my = cw // 2, int(ch * 0.62)
        winapi.mouse_move(cl + mx, ct + my)
        time.sleep(0.4)
        r = vision.find_ring(grab(*rect), b)
        if r is None:
            print("ring not found")
            return
        rx, ry = int(r.x), int(r.y)
        box = (cl + max(0, rx - 140), ct + max(0, ry - 300), 280, 380)
        print("ring at", rx, ry, "recording box", box)

        frames, times, clicks = [], [], []
        t0 = time.perf_counter()

        def record_until(t_stop):
            while time.perf_counter() < t_stop:
                f = grab(*box)[::2, ::2, :3].mean(axis=2).astype(np.uint8)
                frames.append(f)
                times.append(time.perf_counter() - t0)

        def click():
            clicks.append(time.perf_counter() - t0)
            winapi.mouse_button(True)
            time.sleep(0.012)
            winapi.mouse_button(False)

        def plan():
            t = 0.5
            out = []
            for _ in range(3):
                out.append(t)
                t += 1.0
            for gap in (0.10, 0.20, 0.30, 0.40, 0.55):
                out += [t, t + gap]
                t += gap + 1.2
            k = t
            while k < t + 1.5:
                out.append(k)
                k += 0.1
            return out, k + 1.0

        times_to_click, t_last = plan()
        for tc in times_to_click:
            if winapi.key_down_now(winapi.VK_F8) or not winapi.is_foreground(hwnd):
                print("stopped")
                break
            record_until(t0 + tc)
            winapi.mouse_move(cl + mx, ct + my)  # keep the hammer parked
            click()
        record_until(t0 + t_last)
    config.DIR.mkdir(parents=True, exist_ok=True)
    path = config.DIR / "slam_probe.npz"
    np.savez_compressed(path, frames=np.array(frames), times=np.array(times),
                        clicks=np.array(clicks), ring=np.array([rx - (box[0] - cl), ry - (box[1] - ct)]))
    print("saved", path, len(frames), "frames,", len(clicks), "clicks,",
          f"{len(frames) / max(1e-3, times[-1]):.0f} fps")


if __name__ == "__main__":
    main()
