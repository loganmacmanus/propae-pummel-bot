"""Dev tool: bring Roblox to the front and let the bot play ONE round (it presses F at the
machine or clicks Play Again itself), printing its log and saving a screenshot every few
seconds. F8 stops it.  Run:  python -m tools.live_round <screenshot_dir>"""
import ctypes
import os
import queue
import sys
import time

import mss
import numpy as np
from PIL import Image

from propae_bot import winapi
from propae_bot.bot import Bot, BotSettings

user32 = ctypes.windll.user32


def focus(hwnd: int) -> bool:
    """SetForegroundWindow is refused for background processes unless a key was just
    pressed; tapping Alt first is the usual way round that."""
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.keybd_event(0x12, 0, 0, 0)
    user32.keybd_event(0x12, 0, 2, 0)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.4)
    return winapi.is_foreground(hwnd)


def main(out_dir: str, max_secs: float = 150.0, **brain_overrides) -> None:
    if brain_overrides:  # experiments: python -m tools.live_round dir king_retry=0.35
        from propae_bot import bot as botmod
        from propae_bot.brain import Brain, BrainParams
        botmod.Brain = lambda board: Brain(board, BrainParams(**brain_overrides))
        print("brain overrides:", brain_overrides)
    os.makedirs(out_dir, exist_ok=True)
    hwnd = winapi.find_roblox()
    if not hwnd:
        print("Roblox not found")
        return
    print("focused:", focus(hwnd))
    q: queue.Queue = queue.Queue(maxsize=10000)
    bot = Bot(BotSettings(goal="1", auto_replay=True, humanize=True), q)
    bot.start()
    t0 = time.time()
    last_shot = 0.0
    last_status = None
    with mss.MSS() as sct:
        while bot.is_alive() and time.time() - t0 < max_secs:
            if winapi.key_down_now(winapi.VK_F8):
                print("F8 - stopping")
                break
            while True:
                try:
                    s = q.get_nowait()
                except queue.Empty:
                    break
                if s.log:
                    print(f"[{time.time() - t0:5.1f}s] {s.log}", flush=True)
                if s.status != last_status:
                    last_status = s.status
                    print(f"[{time.time() - t0:5.1f}s] status: {s.status}  {s.detail}", flush=True)
                snap = s
            if time.time() - last_shot > 6.0:
                last_shot = time.time()
                rect = winapi.client_rect(hwnd)
                if rect:
                    img = np.asarray(sct.grab({"left": rect[0], "top": rect[1],
                                               "width": rect[2], "height": rect[3]}))
                    Image.fromarray(img[::2, ::2, 2::-1]).save(
                        os.path.join(out_dir, f"live_{int(time.time() - t0):03d}.jpg"), quality=80)
            time.sleep(0.05)
    bot.stop()
    bot.join(timeout=3)
    while True:
        try:
            s = q.get_nowait()
        except queue.Empty:
            break
        if s.log:
            print(f"[{time.time() - t0:5.1f}s] {s.log}")
        snap = s
    try:
        print(f"end: score={snap.score} hits={snap.hits} swings={snap.swings} "
              f"dodged={snap.dodged} kings={snap.kings} aim_error={snap.aim_error:.2f} "
              f"rounds={snap.games_done}")
    except NameError:
        pass
    m = bot.cal
    print(f"map: x={m.kx:.3f}*m+{m.cx:.1f}  y={m.ky:.3f}*m+{m.cy:.1f}  samples={m.n}")


if __name__ == "__main__":
    kw = dict(a.split("=") for a in sys.argv[2:])
    main(sys.argv[1] if len(sys.argv) > 1 else "live_shots",
         **{k: float(v) for k, v in kw.items()})
