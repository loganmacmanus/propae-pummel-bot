"""The bot loop: capture -> vision -> tracker -> brain -> humanized mouse swings."""
from __future__ import annotations

import collections
import json
import math
import queue
import random
import threading
import time
from dataclasses import dataclass, field

import mss
import numpy as np

from . import config, winapi
from .aim import SETTLE, HammerMap, RelativeAim
from .brain import Brain
from .human import Humanizer, HumanProfile
from .tracker import Tracker
from .fastgrab import FastGrab
from .vision import (Board, Propae, Ring, disconnected, end_buttons, find_board, find_indigo, find_king,
                     find_play_again,
                     find_play_prompt, find_propaes, find_ring, quit_visible, read_score)

SADDLE_SCORE = 50_000
# The ring counts as "on target" within this many ring radii: a Propae body is about a
# ring wide, so this still hits, and it saves a re-aim (~0.1 s) on most swings.
ARRIVE = 0.45
QUICK = True        # click without waiting to see the ring once the mapping is trusted
QUICK_DELAY = 0.015  # s between the mouse move and the click in a quick swing
CHECK_EVERY = 8     # every 8th swing waits and checks where the ring really lands
COOLDOWN = 0.205    # s between accepted hammer clicks (slam lands ~0.13 s after a click)
SCORE_EVERY = 0.1   # s between SCORE reads (logged: they show which clicks landed)
DECIDE_AFTER = 0.16 # keep the mouse still until the last slam has landed (~0.13 s)
# goal key -> (max games, stop early once a game scores this much or more)
GOALS = {
    "1": (1, None),
    "5": (5, None),
    "10": (10, None),
    "saddle": (25, SADDLE_SCORE),
}


@dataclass
class BotSettings:
    goal: str = "saddle"
    auto_replay: bool = True       # click "Play Again" between games (costs 250 each)
    humanize: bool = True


@dataclass
class Snapshot:
    """What the GUI shows. Sent from the bot thread through a queue."""
    status: str = "Idle"
    detail: str = ""
    running: bool = False
    score: int = 0           # read from the machine's SCORE display
    hits: int = 0
    swings: int = 0
    dodged: int = 0          # indigo (-200) Propaes we saw and stayed away from
    kings: int = 0
    big_hammer: bool = False
    games_done: int = 0
    games_total: int = 1
    propaes: list = field(default_factory=list)  # (nx, ny, kind) in -1..1 board coords
    ring: tuple | None = None    # hammer ring (nx, ny, radius / board half-width)
    aim: tuple | None = None     # where the bot is swinging next (nx, ny)
    aim_error: float = 0.0       # how far swings land from their target (ring radii)
    log: str | None = None
    result: dict | None = None


def _scaled(p: Propae, k: float) -> Propae:
    """A Propae found on a k-times smaller picture, in full-size coordinates."""
    return Propae(x=p.x * k, y=p.y * k, kind=p.kind, area=p.area * k * k, top=p.top * k,
                  bottom=p.bottom * k, left=p.left * k, right=p.right * k)


@dataclass
class _RoundState:
    """What the vision worker shares with the hammer loop (guarded by a lock)."""
    rx: float
    ry: float
    tracks: list = field(default_factory=list)
    t: float = 0.0
    ring_seen: tuple | None = None
    ring_t: float = 0.0
    frame: tuple | None = None    # newest (half-size image, time) from the capture thread
    frames: int = 0
    vframes: int = 0
    last_tracks_t: float = 0.0
    live_score: int = 0
    hits: int = 0
    kings: int = 0
    golds_seen: int = 0
    golds_swung: int = 0
    dodged: set = field(default_factory=set)
    ended: bool = False
    closed: bool = False
    lost: bool = False
    stop: bool = False


class Bot(threading.Thread):
    def __init__(self, settings: BotSettings, out: queue.Queue):
        super().__init__(daemon=True, name="propae-bot")
        self.s = settings
        self.out = out
        self._stop = threading.Event()
        self.rng = random.Random()
        self.human = Humanizer(HumanProfile(enabled=settings.humanize), self.rng)
        self.max_games, self.stop_score = GOALS.get(settings.goal, GOALS["saddle"])
        self.games_done = 0
        self.best = 0
        self.snap = Snapshot(running=True, games_total=self.max_games)
        self.cal = HammerMap()   # mouse -> hammer ring mapping, kept across rounds
        self._mouse = None       # where we last sent the mouse (screen px)
        self._mouse_t = 0.0      # when
        self.f_presses = 0       # F presses in a row that didn't start a round
        self._swing_no = 0
        self._last_click = -1e9
        self._recent_err = 1.0   # how far checked swings landed from target (ring radii)
        self.last_f = -1e9
        self._swings_log: list = []
        self._click_times: list = []
        self._latest_tracks = None
        self._tls = threading.local()
        self._hwnd = None
        self._stats: dict = {}

    # ------------------------------------------------------------------ plumbing
    def stop(self) -> None:
        self._stop.set()

    @property
    def stopping(self) -> bool:
        return self._stop.is_set()

    def _emit(self, **kw) -> None:
        for k, v in kw.items():
            setattr(self.snap, k, v)
        s = Snapshot(**{**self.snap.__dict__})
        self.snap.log = None
        self.snap.result = None
        try:
            self.out.put_nowait(s)
        except queue.Full:
            pass

    def log(self, msg: str) -> None:
        self._emit(log=time.strftime("%H:%M:%S  ") + msg)

    def _sleep(self, secs: float) -> bool:
        """Interruptible sleep. Returns False if the bot was stopped."""
        return not self._stop.wait(secs)

    @property
    def finished(self) -> bool:
        if self.games_done >= self.max_games:
            return True
        return self.stop_score is not None and self.best >= self.stop_score

    # ------------------------------------------------------------------ main
    def run(self) -> None:
        try:
            with mss.mss() as sct:
                self.sct = sct
                self._main()
        except Exception as e:  # noqa: BLE001 - surface any crash in the GUI
            self.log(f"Error: {e!r}")
        finally:
            winapi.release_all_keys()
            self._emit(running=False, status="Stopped", detail="")

    def _grab(self, left: int, top: int, w: int, h: int) -> np.ndarray:
        # mss objects belong to the thread that made them; the vision worker has its own
        sct = getattr(self._tls, "sct", None) or self.sct
        return np.asarray(sct.grab({"left": left, "top": top, "width": w, "height": h}))

    def _window(self):
        hwnd = winapi.find_roblox()
        if not hwnd:
            self._emit(status="Waiting for Roblox", detail="Open Roblox (windowed).")
            return None, None
        if winapi.is_minimized(hwnd):
            self._emit(status="Roblox is minimized", detail="Restore the Roblox window.")
            return hwnd, None
        return hwnd, winapi.client_rect(hwnd)

    def _main(self) -> None:
        goal = ("until a round scores 50,000+" if self.stop_score
                else f"{self.max_games} round(s)")
        self.log(f"Started - goal: {goal}.")
        played_in_view = False  # did we play the round whose end screen is showing?
        while not self.stopping and not self.finished:
            hwnd, rect = self._window()
            if not rect:
                self._sleep(0.5)
                continue
            img = self._grab(*rect)
            if disconnected(img):
                self._lost_connection()
                break
            pa = find_play_again(img)
            board = find_board(img)
            if pa is not None:
                if played_in_view:
                    played_in_view = False
                    self._game_over(rect, board)
                    continue
                if self.s.auto_replay and not self.finished:
                    self._play_again(hwnd, rect)
                else:
                    self._emit(status="Round over",
                               detail="Press Play Again in Roblox for another round.")
                    self._sleep(0.3)
                continue
            if board is None or not quit_visible(img):
                if (self.s.auto_replay and not self.finished and self.f_presses < 3 and
                        winapi.is_foreground(hwnd) and find_play_prompt(img) is not None and
                        time.perf_counter() - self.last_f > 6.0):
                    if not self._sleep(self.human.pause_between_games()
                                       if self.games_done else 0.8):
                        break
                    if find_play_prompt(self._grab(*rect)) is not None and \
                            winapi.is_foreground(hwnd):
                        self.log("At the machine - pressing F to start a round "
                                 "(250 Loomicoins).")
                        winapi.key_event("f", up=False)
                        time.sleep(self.rng.uniform(0.05, 0.11))
                        winapi.key_event("f", up=True)
                        self.f_presses += 1
                        self.last_f = time.perf_counter()
                    continue
                self._emit(status="Waiting for a round",
                           detail="Stand at a Propae Pummel machine and press F to play "
                                  "(250 Loomicoins). The bot takes over when the board appears.")
                self._sleep(0.25)
                continue
            self.f_presses = 0
            board = self._steady_board(rect) or board
            if self._play_game(hwnd, rect, board):
                played_in_view = True
        if not self.stopping:
            done = (f"Best score {self.best:,}." if self.best else "")
            if self.stop_score and self.best >= self.stop_score:
                self.log(f"Saddle score reached ({self.best:,})! Stopping.")
            else:
                self.log("All rounds finished.")
            self._emit(status="Done", detail=f"Played {self.games_done} round(s). {done}")

    def _lost_connection(self) -> None:
        self.log("Roblox shows 'Disconnected' (idle kick or lost connection) - stopping.")
        self._emit(status="Roblox disconnected",
                   detail="Reconnect in Roblox, go back to a Propae Pummel machine, then "
                          "press Start again.")
        self._stop.set()

    def _steady_board(self, rect) -> Board | None:
        """Median of a few board reads: the hammer or a Propae can hide part of the rim."""
        boards = []
        for _ in range(5):
            b = find_board(self._grab(*rect))
            if b is not None:
                boards.append((b.cx, b.cy, b.ax, b.ay))
            time.sleep(0.03)
        if len(boards) < 2:
            return None
        return Board(*np.median(np.array(boards), axis=0).tolist())

    # ------------------------------------------------------------------ one round
    def _play_game(self, hwnd: int, rect, board_full: Board) -> bool:
        """Play until the Play Again button shows. Returns True if the round ended.

        Two loops run side by side:
          - a vision worker (thread) screenshots the board nonstop, tracks every Propae,
            the hammer ring, the score, the King's cape and the end-of-round buttons;
          - this hammer loop only swings: just before the hammer's cooldown ends it takes
            the newest picture, picks a target, moves and clicks the moment it can.
        So looking never costs swings, and every choice uses a picture that is only a few
        hundredths of a second old."""
        self._hwnd = hwnd
        bx, by, bw, bh = board_full.bbox
        cl, ct, cw, ch = rect
        left = max(0, int(bx - 0.02 * bw))
        top = max(0, int(by - 0.45 * bh))
        right = min(cw, int(bx + bw + 0.02 * bw))
        bottom = min(ch, int(by + bh))
        sx, sy = cl + left, ct + top          # screen position of the capture
        W, H = right - left, bottom - top
        board = Board(board_full.cx - left, board_full.cy - top, board_full.ax, board_full.ay)

        tracker = Tracker(board)
        brain = Brain(board)
        cal = self.cal
        cal.reset_for(cw, ch, board_full.cx, board_full.cy, board_full.ax, board_full.ay)
        margin = 8

        def reachable(x, y):
            """The hammer moves by mouse movement and stops at the rim: all of the floor."""
            return board.norm(x, y) < 0.97

        rel = RelativeAim(board.cy, board.ay)

        self.log(f"Round {self.games_done + 1}: playing.")
        self._emit(status="Playing", detail="", score=0, hits=0, swings=0, dodged=0, kings=0,
                   big_hammer=False, aim_error=0.0, ring=None, aim=None)

        lock = threading.Lock()
        st = _RoundState(rx=0.10 * board.ax, ry=0.10 * board.ay)
        st.last_tracks_t = time.perf_counter()
        cond = threading.Condition()
        workers = [
            threading.Thread(target=self._capture_loop, daemon=True, name="capture",
                             args=(st, cond, sx, sy, W, H)),
            threading.Thread(target=self._vision_worker, daemon=True, name="vision",
                             args=(st, lock, cond, tracker, brain, board, rect, sx, sy, W, H)),
            threading.Thread(target=self._slow_worker, daemon=True, name="status",
                             args=(st, lock, brain, board_full, rect)),
        ]
        for w_ in workers:
            w_.start()
        t_round = time.perf_counter()

        fresh_bad: list = []   # indigo Propaes seen in the latest close-up look

        def grab_ring(cx, cy, half):
            """Find the ring in a small box around (cx, cy), capture coordinates. Also
            notes any indigo Propae in that box: one may have popped up since we chose."""
            x0, y0 = int(max(0, cx - half)), int(max(0, cy - half))
            x1, y1 = int(min(W, cx + half)), int(min(H, cy + half))
            if x1 - x0 < 20 or y1 - y0 < 20:
                return None
            box = self._grab(sx + x0, sy + y0, x1 - x0, y1 - y0)
            fresh_bad[:] = [(x0 + bx_, y0 + by_, w_)
                            for bx_, by_, w_ in find_indigo(box, board, x0, y0)]
            r_ = find_ring(box)
            return None if r_ is None else (x0 + r_.x, y0 + r_.y)

        def nb(x, y):
            return (x - board.cx) / board.ax, (y - board.cy) / board.ay

        def latest_tracks():
            with lock:
                return list(st.tracks)
        self._latest_tracks = latest_tracks

        # find the hammer: wait for the vision worker to see the ring standing still
        t_wait = time.perf_counter() + 2.0
        winapi.mouse_move_rel(3, 3)   # makes sure the ring is drawn
        while not rel.known() and time.perf_counter() < t_wait and not self.stopping:
            time.sleep(0.03)
            with lock:
                if st.ring_seen is not None:
                    rel.observe(st.ring_seen[0], st.ring_seen[1], st.ring_t)
        if rel.known():
            self.log("Found the hammer.")

        swings = 0
        paused = False
        last_emit = 0.0
        aim_err = 0.0
        aim_shown = None
        ended = False
        try:
            while not self.stopping:
                now = time.perf_counter()
                fg = winapi.is_foreground(hwnd)
                if not fg and not paused:
                    paused = True
                    self._emit(status="Paused - Roblox not focused",
                               detail="Click the Roblox window to keep playing.")
                elif fg and paused:
                    paused = False
                    self._emit(status="Playing", detail="")
                if st.lost:
                    self._lost_connection()
                    return False
                if st.closed:
                    self.log("The game view closed - waiting for the next round.")
                    return False
                if st.ended:
                    ended = True
                    break

                if now - last_emit > 0.1:
                    last_emit = now
                    with lock:
                        snap_tracks = list(st.tracks)
                        rs, rxs = st.ring_seen, st.rx
                    self._emit(score=st.live_score, hits=st.hits, swings=swings,
                               dodged=len(st.dodged), kings=st.kings, big_hammer=brain.big,
                               propaes=[(*nb(t.x, t.y), t.kind) for t in snap_tracks],
                               ring=(*nb(*rs), rxs / board.ax) if rs else None,
                               aim=nb(*aim_shown) if aim_shown else None,
                               aim_error=aim_err)

                if not fg:
                    time.sleep(0.02)
                    continue
                # Decide late: the last slam lands ~0.13 s after its click and the hammer
                # can't swing again until 0.2 s. Until then, let the worker keep looking.
                ready_at = self._last_click + DECIDE_AFTER
                if now < ready_at:
                    winapi.precise_sleep_until(min(ready_at, now + 0.02))
                    continue
                with lock:
                    tracks = list(st.tracks)
                    rx, ry, ring_seen, ring_t = st.rx, st.ry, st.ring_seen, st.ring_t
                if ring_seen is not None:
                    e_px = rel.observe(ring_seen[0], ring_seen[1], ring_t,
                                       near_rim=board.norm(*ring_seen) > 0.85)
                    if e_px is not None:
                        aim_err = 0.8 * aim_err + 0.2 * e_px / rx
                if not rel.known():
                    time.sleep(0.01)
                    continue
                with lock:
                    here = rel.pos
                    aim = brain.choose(tracks, time.perf_counter(), here, rx, ry, reachable)
                    main = (next((t for t in tracker.tracks if t.id == aim.main), None)
                            if aim is not None else None)
                if aim is None:
                    time.sleep(0.004)
                    continue
                if main is not None and self.human.skip(aim.value) and main.swings == 0:
                    main.swings = 99  # let this one go, like a person sometimes does
                    continue
                jx, jy = self.human.jitter(aim.x, aim.y, 0.5 * rx, 0.5 * ry)
                # jitter must not push the ring towards an indigo or out of reach
                if not brain.is_safe(jx, jy, tracks, rx, ry) or not reachable(jx, jy):
                    jx, jy = aim.x, aim.y
                aim_shown = (jx, jy)
                clicked, landed = self._swing_rel(rel, jx, jy, rx, ry, tracks, brain)
                if self.stopping:
                    break
                if self._swings_log:
                    self._swings_log[-1].update(kind=main.kind if main else "king",
                                                big=brain.big, clicked=clicked,
                                                pt=round(self._last_click, 3),
                                                age=round(time.perf_counter() - main.first, 2)
                                                if main else None,
                                                n_under=len(aim.targets),
                                                tid=main.id if main else None,
                                                tpos=[round(main.x), round(main.y)] if main else None,
                                                tsize=[round(main.right - main.left),
                                                       round(main.bottom - main.top)] if main else None)

                if clicked:
                    t_sw = time.perf_counter()
                    swings += 1
                    ids = set(aim.targets)
                    spot = landed or (jx, jy)
                    with lock:
                        brain.note_swing(jx, jy, t_sw)
                        for t in tracker.tracks:
                            if t.id in ids:
                                if not t.swings:
                                    t.first_swing = t_sw
                                t.swings += 1
                                t.swung_at = t_sw
                                # did the ring really sit on it when we clicked?
                                t.covered = math.hypot((t.x - spot[0]) / rx,
                                                       (t.y - spot[1]) / ry) < 0.9
        finally:
            st.stop = True
            for w_ in workers:
                w_.join(timeout=1.0)
            secs = max(1e-3, time.perf_counter() - t_round)
            self.log(f"Vision: {st.frames / secs:.0f} screen grabs/s, "
                     f"{st.vframes / secs:.0f} frames analysed/s.")
        winapi.release_all_keys()
        t_now = time.perf_counter()
        for ta in brain.king_appeared:
            self._swings_log.append({"t": round(time.time() - (t_now - ta), 3),
                                     "event": "king_appeared"})
        self._swings_log.append({"event": "aim", "errors_px": rel.errors[-400:],
                                 "gains": [round(rel.kx0, 3), round(rel.sx, 3),
                                           round(rel.ky0, 3), round(rel.sy, 3)],
                                 "rx": round(st.rx, 1)})
        for pt, near, big in self._click_times:
            self._swings_log.append({"event": "click", "pt": round(pt, 3),
                                     "indigo_radii": near, "big": big})
        self._click_times = []
        self._flush_swing_log()
        self._stats = {"hits": st.hits, "swings": swings, "dodged": len(st.dodged),
                       "kings": st.kings, "golds_seen": st.golds_seen,
                       "golds_swung": st.golds_swung}
        return ended and not self.stopping

    def _calibrate(self, cal: HammerMap, board: Board, rect, left, top, sx, sy, W, H) -> None:
        """Before the first swing of a round: move the mouse to two spots (no clicks) and
        see where the hammer ring lands, so the very first swings already aim right. The
        mapping's offset shifts by up to ~100 px between rounds; without this the first
        few swings of a round hit the rim or the carpet."""
        cl, ct, cw, ch = rect
        found = []
        for fx, fy in ((0.0, 0.0), (0.35, 0.3), (-0.35, 0.25)):
            want = (board.cx + fx * board.ax + left, board.cy + fy * board.ay + top)
            mx, my = cal.mouse_for(*want)
            mx = min(max(mx, 8), cw - 8)
            my = min(max(my, 8), ch - 8)
            winapi.mouse_move(cl + mx, ct + my)
            self._mouse = (cl + mx, ct + my)
            self._mouse_t = time.perf_counter()
            time.sleep(0.09)
            prev = None
            for _ in range(6):   # until the ring stands still in two reads
                r = find_ring(self._grab(sx, sy, W, H), board)
                if r is not None and prev is not None and                         abs(r.x - prev.x) < 3 and abs(r.y - prev.y) < 3:
                    cal.add(mx, my, r.x + left, r.y + top)
                    found.append((r.x - want[0] + left, r.y - want[1] + top))
                    break
                prev = r
                time.sleep(0.02)
        if found:
            self._recent_err = 0.2   # offset fixed from real readings: quick swings are fine
            self.log(f"Aim calibrated ({len(found)} points).")

    def _make_grabber(self, left: int, top: int, w: int, h: int, scale: int):
        """Fast half-size screen grabber (tests replace this)."""
        return FastGrab(left, top, w, h, scale)

    def _capture_loop(self, st, cond, sx, sy, W, H) -> None:
        """Thread 1: grab the board at half size on every screen refresh (~13 ms each:
        Windows hands out one new picture per refresh) and hand it to the vision thread."""
        g = None
        try:
            g = self._make_grabber(sx, sy, W, H, 2)
            while not st.stop and not self.stopping:
                img = g.grab()
                t = time.perf_counter()
                with cond:
                    st.frame = (img, t)
                    st.frames += 1
                    cond.notify()
        except Exception as e:  # noqa: BLE001
            self.log(f"Capture error: {e!r}")
            st.closed = True
        finally:
            if g is not None:
                g.close()

    def _vision_worker(self, st, lock, cond, tracker, brain, board, rect, sx, sy, W, H) -> None:
        """Thread 2: process every new frame as soon as it arrives."""
        try:
            self._vision_loop(st, lock, cond, tracker, brain, board)
        except Exception as e:  # noqa: BLE001 - a dead worker must not leave the bot blind
            self.log(f"Vision error: {e!r}")
            st.closed = True

    def _vision_loop(self, st, lock, cond, tracker, brain, board) -> None:
        hb = Board(board.cx / 2, board.cy / 2, board.ax / 2, board.ay / 2)  # half-size frame
        big_votes = -2
        seen_finished = 0
        last_t = 0.0
        while not st.stop and not self.stopping:
            with cond:
                if st.frame is None or st.frame[1] == last_t:
                    cond.wait(0.05)
                if st.frame is None or st.frame[1] == last_t:
                    continue
                img, t_cap = st.frame
            last_t = t_cap
            # every 4th full-res pixel: 99% the same Propaes as full detail, 3x faster
            ps = [_scaled(p, 2) for p in find_propaes(img, hb, step=2, fast=True)]
            ring = find_ring(img, hb, step=2)
            if ring is not None:
                ring = Ring(ring.x * 2, ring.y * 2, ring.rx * 2, ring.ry * 2)
            kc = None
            with lock:
                king_now = brain.king_active(t_cap) or any(t.kind == "king" for t in st.tracks)
            if king_now:
                k_ = find_king(img, hb)
                if k_ is not None:
                    kc = (k_[0] * 2, k_[1] * 2)
            with lock:
                st.vframes += 1
                tracks = tracker.update(ps, t_cap)
                st.tracks = tracks
                st.t = t_cap
                if tracks:
                    st.last_tracks_t = t_cap
                if ring is not None and ring.rx > 0.04 * board.ax:
                    st.rx, st.ry = ring.rx, ring.ry
                    st.ring_seen = (ring.x, ring.y)
                    st.ring_t = t_cap
                    # normal ring ~0.10 of the board half-width, big hammer ~0.24-0.33;
                    # two reads in a row to switch either way (a half-hidden ring reads small)
                    rel = ring.rx / board.ax
                    big_votes = (big_votes + 1) if rel > 0.18 else \
                        (big_votes - 1) if rel < 0.14 else big_votes
                    big_votes = max(-2, min(2, big_votes))
                was_big = brain.big
                if big_votes >= 2:
                    brain.big = True
                elif big_votes <= -2:
                    brain.big = False
                if kc is not None:
                    brain.king_cape = (kc[0], kc[1], t_cap)
                # outcome of earlier swings
                fin = tracker.finished
                for t in fin[seen_finished:]:
                    if t.kind in ("gold", "lightblue") and t.seen >= 3:
                        self._swings_log.append({
                            "t": round(time.time(), 3), "event": "rare", "kind": t.kind,
                            "life": round(t.last - t.first, 2), "swings": t.swings,
                            "y": round(t.y), "why": brain.why.get(t.id, {})})
                    if t.kind == "gold" and t.seen >= 3:
                        st.golds_seen += 1
                        st.golds_swung += t.swings > 0
                        self._swings_log.append({
                            "t": round(time.time(), 3), "event": "gold",
                            "life": round(t.last - t.first, 2), "swings": t.swings,
                            "x": round(t.x), "y": round(t.y), "big": brain.big,
                            "king": brain.king_active(t.last)})
                    if t.swings and t.swings < 90 and t.kind != "king":
                        self._swings_log.append({
                            "t": round(time.time(), 3), "event": "target", "kind": t.kind,
                            "tid": t.id,
                            "life": round(t.last - t.first, 2),
                            "age_at_first_swing": round(t.first_swing - t.first, 2),
                            "gone_after_last_swing": round(t.last - t.swung_at, 2),
                            "swings": t.swings, "covered": t.covered, "big": brain.big})
                    # a hit: the ring was on it at the click and it was gone right after
                    if t.swings and t.covered and 0 <= t.last - t.swung_at < 0.4:
                        st.hits += 1
                        if t.kind == "king":
                            st.kings += 1
                seen_finished = len(fin)
                for t in tracks:
                    if t.kind == "indigo":
                        st.dodged.add(t.id)
            if brain.big and not was_big:
                self.log("King down - big hammer! Sweeping the board.")

    def _slow_worker(self, st, lock, brain, board_full, rect) -> None:
        """Thread 3: the things that don't need every frame: the SCORE display (~10x a
        second, from a small full-size grab), and twice a second the end-of-round buttons,
        a Roblox disconnect, or the game view closing."""
        try:
            with mss.MSS() as sct:
                self._tls.sct = sct
                self._slow_loop(st, lock, brain, board_full, rect)
        except Exception as e:  # noqa: BLE001
            self.log(f"Status error: {e!r}")
            st.closed = True

    def _slow_loop(self, st, lock, brain, board_full, rect) -> None:
        cl, ct, cw, ch = rect
        bx, by, bw, bh = board_full.bbox
        # the score display's box (same region read_score() looks in), in client px
        sx0, sy0 = max(0, int(bx + 0.30 * bw)), max(0, int(by - 0.42 * bh))
        sx1, sy1 = min(cw, int(bx + 0.85 * bw)), max(1, int(by - 0.02 * bh))
        sboard = Board(board_full.cx - sx0, board_full.cy - sy0, board_full.ax, board_full.ay)
        scores: collections.deque = collections.deque(maxlen=5)
        last_panel = 0.0
        end_seen = 0
        no_quit_since = 0.0
        while not st.stop and not self.stopping:
            now = time.perf_counter()
            if now - last_panel > 0.5:
                last_panel = now
                full = self._grab(*rect)
                if disconnected(full):
                    st.lost = True
                    return
                quit_btn, again_btn = end_buttons(full)
                if again_btn is not None:
                    end_seen += 1
                    if end_seen >= 2:   # seen twice in a row: the round really ended
                        st.ended = True
                        return
                else:
                    end_seen = 0
                # Quit button gone AND board gone = we left the machine. (Quit alone can
                # be hidden by a Windows notification popping up over that corner.)
                if quit_btn is not None or now - st.last_tracks_t < 1.5:
                    no_quit_since = 0.0
                else:
                    no_quit_since = no_quit_since or now
                    if now - no_quit_since > 2.5 and find_board(self._grab(*rect)) is None:
                        st.closed = True
                        return
            box = self._grab(cl + sx0, ct + sy0, sx1 - sx0, sy1 - sy0)
            t_s = time.perf_counter()
            sc = read_score(box, sboard)
            if sc is not None:
                with lock:
                    if scores and scores[-1] == sc:
                        st.live_score = sc   # two matching reads in a row: trust it
                    scores.append(sc)
                    self._swings_log.append({"t": round(time.time(), 3), "event": "score",
                                             "pt": round(t_s, 3), "score": sc,
                                             "big": brain.big,
                                             "king": brain.king_active(t_s)})
            time.sleep(max(0.0, SCORE_EVERY - (time.perf_counter() - now)))

    def _swing_rel(self, rel: RelativeAim, tx, ty, rx, ry, tracks, brain):
        """Nudge the mouse so the hammer lands on (tx, ty), then click (see aim.py)."""
        mdx, mdy = rel.nudge_for(tx, ty)
        if abs(mdx) + abs(mdy) >= 2:
            if not self.human.flick_rel(mdx, mdy, should_stop=lambda: self.stopping):
                return False, None
            rel.moved(tx, ty, mdx, mdy, time.perf_counter())
        winapi.precise_sleep_until(rel.moved_at + QUICK_DELAY)
        spot = (tx, ty)
        if not winapi.is_foreground(self._hwnd) or not brain.is_safe(tx, ty, tracks, rx, ry):
            return False, None
        clicked = self._click(spot, brain, rx, ry)
        self._log_swing({"t": round(time.time(), 3), "target": [round(tx), round(ty)],
                         "nudge": [mdx, mdy], "quick": True})
        return clicked, spot if clicked else None

    def _swing(self, hmap: HammerMap, tx, ty, rx, ry, rect, left, top, grab_ring,
               board: Board, tracks, brain, fresh_bad, pre,
               careful: bool = False) -> tuple[bool, tuple | None]:
        """Put the ring on (tx, ty) (capture px) and click.

        The game locks the cursor to the window centre and puts the ring at a linear
        function of where the mouse was sent (see aim.py), about 55 ms later. So: send the
        mouse to the inverse of that mapping, wait for the ring, check it, fix once if the
        mapping was off, click. Returns (clicked, ring position seen)."""
        cl, ct, cw, ch = rect
        margin = 8

        def d_rx(a_, b_):
            return math.hypot((a_[0] - b_[0]) / rx, (a_[1] - b_[1]) / ry)

        def mouse_for(x, y):  # capture px of the ring -> client px of the mouse
            mx_, my_ = hmap.mouse_for(x + left, y + top)
            return (min(max(mx_, margin), cw - margin), min(max(my_, margin), ch - margin))

        T = (tx, ty)
        mx, my = mouse_for(tx, ty)
        if self._mouse is not None and math.hypot(cl + mx - self._mouse[0],
                                                  ct + my - self._mouse[1]) < 4:
            t_move = self._mouse_t   # already there (e.g. the King): no move, no wait
        else:
            if not self.human.flick(cl + mx, ct + my, start=self._mouse,
                                    should_stop=lambda: self.stopping):
                return False, None
            self._mouse = (cl + mx, ct + my)
            t_move = self._mouse_t = time.perf_counter()

        # Quick swing: once the mapping is trusted, click right after the move instead of
        # waiting ~65 ms to *see* the ring (that delay is mostly screen lag; the game knows
        # the hammer's new spot after about one frame). Every few swings is still a
        # checked one, so the mapping keeps up with the camera's slow drift.
        self._swing_no += 1
        # with the big hammer the ring is ~3x wider than any aim error: never wait
        if (brain.big or brain.chose_king) and hmap.n >= 2 or (
                QUICK and hmap.n >= 2 and self._recent_err < 0.35 and not careful and
                self._swing_no % CHECK_EVERY != 0):
            winapi.precise_sleep_until(t_move + QUICK_DELAY)
            spot = (hmap.ring_for(mx, my)[0] - left, hmap.ring_for(mx, my)[1] - top)
            if not winapi.is_foreground(self._hwnd) or                     not brain.is_safe(*spot, tracks, rx, ry):
                return False, None
            if not self._click(spot, brain, rx, ry):
                return False, None
            self._log_swing({"t": round(time.time(), 3), "target": [round(tx), round(ty)],
                             "mouse": [round(mx), round(my)], "quick": True})
            return True, spot

        far_move = pre is not None and d_rx(T, pre) > 0.5
        seen = last = None
        arrived = corrected = False
        reads = []
        winapi.precise_sleep_until(t_move + SETTLE - 0.012)
        deadline = t_move + SETTLE + 0.09
        half = max(2.6 * rx, 0.22 * board.ax)
        while time.perf_counter() < deadline and not self.stopping:
            r = grab_ring(tx, ty, half)
            t_r = time.perf_counter() - t_move
            if r is not None:
                reads.append((round(1000 * t_r), round(r[0] - tx), round(r[1] - ty)))
                stale = far_move and d_rx(r, pre) < 0.2
                if not stale:
                    seen = r
                    if last is not None and d_rx(r, last) < 0.05:   # settled: learn
                        hmap.add(mx, my, r[0] + left, r[1] + top)
                        if d_rx(r, T) <= ARRIVE:
                            arrived = True
                            break
                        if corrected:
                            break
                        # mapping was off here: re-aim with the updated mapping, once
                        nx, ny = mouse_for(tx, ty)
                        if math.hypot(nx - mx, ny - my) < 2:
                            break
                        mx, my = nx, ny
                        winapi.mouse_move(cl + mx, ct + my)
                        self._mouse = (cl + mx, ct + my)
                        t_move = time.perf_counter()
                        corrected = True
                        pre, far_move, last = r, True, None
                        winapi.precise_sleep_until(t_move + SETTLE - 0.012)
                        deadline = t_move + SETTLE + 0.09
                        continue
                    if d_rx(r, T) <= ARRIVE:
                        arrived = True
                        break
                    last = r
            time.sleep(0.006)
        if seen is not None and not corrected:
            self._recent_err = 0.6 * self._recent_err + 0.4 * d_rx(seen, T)
        elif corrected:
            self._recent_err = max(self._recent_err, 0.5)
        self._log_swing({"t": round(time.time(), 3), "target": [round(tx), round(ty)],
                         "mouse": [round(mx), round(my)], "rx": round(rx, 1),
                         "pre": [round(pre[0]), round(pre[1])] if pre else None,
                         "reads": reads, "arrived": arrived, "corrected": corrected,
                         "map": [round(hmap.kx, 3), round(hmap.cx or 0, 1),
                                 round(hmap.ky, 3), round(hmap.cy or 0, 1), hmap.n]})
        if not winapi.is_foreground(self._hwnd):
            return False, seen
        # the ring is somewhere else and couldn't be fixed: don't waste the swing
        if seen is not None and not arrived and d_rx(seen, T) > 0.7:
            return False, seen
        # last check: never click with the ring on or near an indigo, including one that
        # popped up after we chose this target
        spot = seen or T
        if not brain.is_safe(*spot, tracks, rx, ry):
            return False, seen
        for bx_, by_, bw_ in fresh_bad:
            pad = 0.5 * bw_ / rx
            if math.hypot((spot[0] - bx_) / rx, (spot[1] - by_) / ry) < brain.p.safety + pad:
                return False, seen
        if not self._click(spot, brain, rx, ry):
            return False, seen
        return True, seen

    def _click(self, spot=None, brain=None, rx=None, ry=None) -> bool:
        """Click, but never inside the hammer's cooldown: measured live
        (tools/slam_probe.py), a click less than ~0.2 s after the last accepted one is
        ignored, and the bot would wrongly think it had hit that Propae.
        Right before clicking, look at the vision worker's newest picture once more: if a
        -200 has popped up where the hammer will land, don't click (returns False)."""
        winapi.precise_sleep_until(self._last_click + COOLDOWN)
        if spot is not None and brain is not None and self._latest_tracks is not None:
            if not brain.is_safe(spot[0], spot[1], self._latest_tracks(), rx, ry):
                return False
        self._last_click = time.perf_counter()
        self.human.click()
        near = None
        if spot is not None and self._latest_tracks is not None and rx:
            ds = [math.hypot((t.x - spot[0]) / rx, (t.y - spot[1]) / ry)
                  for t in self._latest_tracks() if t.kind == "indigo"]
            near = round(min(ds), 2) if ds else None
        self._click_times.append((self._last_click, near, bool(brain and brain.big)))
        return True

    def _log_swing(self, entry: dict) -> None:
        """Per-swing timing log (mouse, ring readings, landing) for tuning from live runs.
        Written to %APPDATA%\\PropaeBot\\swings.jsonl at the end of each round."""
        self._swings_log.append(entry)

    def _flush_swing_log(self) -> None:
        if not self._swings_log:
            return
        try:
            config.DIR.mkdir(parents=True, exist_ok=True)
            path = config.DIR / "swings.jsonl"
            if path.exists() and path.stat().st_size > 3_000_000:
                path.unlink()
            with path.open("a", encoding="utf-8") as f:
                for e in self._swings_log:
                    f.write(json.dumps(e) + "\n")
        except OSError:
            pass
        self._swings_log = []

    def _game_over(self, rect, board: Board | None) -> None:
        """Read the final score from the machine's display and record the round."""
        self.games_done += 1
        reads = []
        for _ in range(16):   # ~1.3 s: the big hammer can cover the display at first
            img = self._grab(*rect)
            b = board or find_board(img)
            if b is not None:
                sc = read_score(img, b)
                if sc is not None:
                    reads.append(sc)
            if not self._sleep(0.08):
                break
        score = collections.Counter(reads).most_common(1)[0][0] if reads else None
        st = self._stats
        if score is not None:
            self.best = max(self.best, score)
            tix = score // 1000
            self.log(f"Round {self.games_done}: {score:,} points (~{tix} Tix), "
                     f"{st.get('hits', 0)} hits, golds hit {st.get('golds_swung', 0)}"
                     f"/{st.get('golds_seen', 0)}.")
        else:
            self.log(f"Round {self.games_done} over (couldn't read the score).")
        self._emit(games_done=self.games_done, score=score or 0, propaes=[], ring=None,
                   aim=None, status="Round over", detail="",
                   result={"score": score, "time": time.time(), **st})

    # ------------------------------------------------------------------ replay
    def _play_again(self, hwnd: int, rect) -> bool:
        wait = self.human.pause_between_games() if self.games_done else 0.3
        self._emit(status="Next round soon", detail=f"Play Again in {wait:.0f}s "
                                                    f"(250 Loomicoins)...")
        if not self._sleep(wait):
            return False
        if not winapi.is_foreground(hwnd):
            self._emit(status="Paused - Roblox not focused", detail="Click the Roblox window.")
            self._sleep(0.5)
            return False
        img = self._grab(*rect)
        pos = find_play_again(img)
        if pos is None:
            return False
        x, y = pos
        self.log("Clicking Play Again (250 Loomicoins).")
        self.human.move_and_click(rect[0] + x, rect[1] + y, should_stop=lambda: self.stopping)
        for _ in range(40):  # wait for the button to go away
            if not self._sleep(0.1):
                return False
            if find_play_again(self._grab(*rect)) is None:
                return True
        return False
