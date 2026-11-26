"""The bot loop: capture -> vision -> tracker -> brain -> humanized mouse swings."""
from __future__ import annotations

import collections
import math
import queue
import random
import threading
import time
from dataclasses import dataclass, field

import mss
import numpy as np

from . import winapi
from .aim import AimCalibration
from .brain import Brain
from .human import Humanizer, HumanProfile
from .tracker import Tracker
from .vision import (Board, end_buttons, find_board, find_indigo, find_play_again,
                     find_propaes, find_ring, quit_visible, read_score)

SADDLE_SCORE = 50_000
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
        self.cal = AimCalibration()   # learned on the first swings, kept across rounds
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
        return np.asarray(self.sct.grab({"left": left, "top": top, "width": w, "height": h}))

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
                self._emit(status="Waiting for a round",
                           detail="Stand at a Propae Pummel machine and press E to play "
                                  "(250 Loomicoins). I take over when the board appears.")
                self._sleep(0.25)
                continue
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
        """Play until the Play Again button shows. Returns True if the round ended."""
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
        rx, ry = 0.10 * board.ax, 0.10 * board.ay   # hammer ring size until we see it
        normal_rx = None
        ring_seen = None
        self.log(f"Round {self.games_done + 1}: playing.")
        self._emit(status="Playing", detail="", score=0, hits=0, swings=0, dodged=0, kings=0,
                   big_hammer=False, aim_error=0.0, ring=None, aim=None)

        hits = swings = kings = 0
        dodged: set[int] = set()
        seen_finished = 0
        frame = 0
        paused = False
        last_emit = last_panel = last_score_t = 0.0
        scores: collections.deque = collections.deque(maxlen=5)
        live_score = 0
        no_quit_since = 0.0
        end_seen = 0
        aim_err = 0.0
        aim_shown = None

        fresh_bad: list = []   # indigo Propaes seen in the latest close-up look

        def grab_ring(cx, cy, half):
            """Find the ring in a small box around (cx, cy), capture coordinates. Also
            notes any indigo Propae in that box: one may have popped up since we chose."""
            x0, y0 = int(max(0, cx - half)), int(max(0, cy - half))
            x1, y1 = int(min(W, cx + half)), int(min(H, cy + half))
            if x1 - x0 < 20 or y1 - y0 < 20:
                return None
            box = self._grab(sx + x0, sy + y0, x1 - x0, y1 - y0)
            fresh_bad[:] = [(x0 + bx_, y0 + by_, w_) for bx_, by_, w_ in find_indigo(box, board, x0, y0)]
            r_ = find_ring(box)
            return None if r_ is None else (x0 + r_.x, y0 + r_.y)

        def nb(x, y):
            return (x - board.cx) / board.ax, (y - board.cy) / board.ay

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

            # end of round / left the machine? (full screenshot, ~3x a second)
            if now - last_panel > 0.35:
                last_panel = now
                quit_btn, again_btn = end_buttons(self._grab(*rect))
                if again_btn is not None:
                    end_seen += 1
                    if end_seen >= 2:   # seen twice in a row: the round really ended
                        break
                else:
                    end_seen = 0
                if quit_btn is not None:
                    no_quit_since = 0.0
                else:
                    no_quit_since = no_quit_since or now
                    if now - no_quit_since > 2.5:
                        self.log("The game view closed - waiting for the next round.")
                        return False

            img = self._grab(sx, sy, W, H)
            t_cap = time.perf_counter()
            tracks = tracker.update(find_propaes(img, board), t_cap)
            frame += 1
            if frame % 3 == 0:
                ring = find_ring(img, board)
                if ring is not None and ring.rx > 0.04 * board.ax:
                    rx, ry = ring.rx, ring.ry
                    ring_seen = (ring.x, ring.y)
                    if normal_rx is None or rx < normal_rx:
                        normal_rx = rx
            if t_cap - last_score_t > 1.0:
                last_score_t = t_cap
                sc = read_score(img, board)
                if sc is not None:
                    if scores and scores[-1] == sc:
                        live_score = sc   # two matching reads in a row: trust it
                    scores.append(sc)

            # outcome of earlier swings: a Propae that vanished right after a swing = hit
            fin = tracker.finished
            for t in fin[seen_finished:]:
                if t.swings and 0 <= t.last - t.swung_at < 0.6:
                    hits += 1
                    if t.kind == "king":
                        kings += 1
            seen_finished = len(fin)
            for t in tracks:
                if t.kind == "indigo":
                    dodged.add(t.id)

            if fg:
                cx, cy = winapi.cursor_pos()
                here = ring_seen or cal.ring_for(cx - sx, cy - sy)
                aim = brain.choose(tracks, t_cap, here, rx, ry)
                if aim is not None:
                    main = next(t for t in tracks if t.id == aim.main)
                    if self.human.skip(aim.value) and main.swings == 0:
                        main.swings = 99  # let this one go, like a person sometimes does
                    else:
                        jx, jy = self.human.jitter(aim.x, aim.y, 0.5 * rx, 0.5 * ry)
                        # jitter must not push the ring towards an indigo
                        if not brain.is_safe(jx, jy, tracks, rx, ry):
                            jx, jy = aim.x, aim.y
                        aim_shown = (jx, jy)
                        clicked, landed = self._swing(cal, jx, jy, rx, ry, sx, sy, W, H,
                                                      grab_ring, board, tracks, brain,
                                                      fresh_bad)
                        if self.stopping:
                            break
                        if landed is not None:
                            ring_seen = landed
                            aim_err = 0.8 * aim_err + 0.2 * math.hypot(
                                (landed[0] - jx) / rx, (landed[1] - jy) / ry)
                        if clicked:
                            t_sw = time.perf_counter()
                            brain.note_swing(jx, jy, t_sw)
                            swings += 1
                            ids = set(aim.targets)
                            for t in tracks:
                                if t.id in ids:
                                    t.swings += 1
                                    t.swung_at = t_sw
                            gap = self.human.after_swing()
                            if gap:
                                winapi.precise_sleep_until(time.perf_counter() + gap)
                else:
                    time.sleep(0.003)
            else:
                time.sleep(0.02)

            if now - last_emit > 0.1:
                last_emit = now
                big = normal_rx is not None and rx > 1.5 * normal_rx
                self._emit(score=live_score, hits=hits, swings=swings,
                           dodged=len(dodged), kings=kings, big_hammer=big,
                           propaes=[(*nb(t.x, t.y), t.kind) for t in tracks],
                           ring=(*nb(*ring_seen), rx / board.ax) if ring_seen else None,
                           aim=nb(*aim_shown) if aim_shown else None,
                           aim_error=aim_err)
        winapi.release_all_keys()
        self._stats = {"hits": hits, "swings": swings, "dodged": len(dodged), "kings": kings}
        return not self.stopping

    def _swing(self, cal: AimCalibration, tx, ty, rx, ry, sx, sy, W, H, grab_ring,
               board: Board, tracks, brain, fresh_bad) -> tuple[bool, tuple | None]:
        """Put the ring on (tx, ty) (capture coordinates) and click.
        Moves the mouse, looks where the ring actually landed, corrects once if it is off,
        and teaches the calibration. Returns (clicked, ring position seen)."""

        def clamp(x, y):  # never send the mouse outside the floor area we captured
            return min(max(x, 2), W - 3), min(max(y, 2), H - 3)

        mx, my = clamp(*cal.mouse_for(tx, ty))
        if not self.human.flick(sx + mx, sy + my, should_stop=lambda: self.stopping):
            return False, None
        # the ring follows the mouse within ~2-3 frames; wait, then look where it went
        learning = cal.n < 10
        winapi.precise_sleep_until(time.perf_counter() + max(0.035, self.human.settle()))
        half = max(3.2 * rx, 0.25 * board.ax)
        seen = grab_ring(tx, ty, half)
        if seen is not None and learning:
            # while learning, make sure the ring has stopped before trusting the sample
            time.sleep(0.016)
            again = grab_ring(tx, ty, half)
            if again is not None and math.hypot(again[0] - seen[0], again[1] - seen[1]) > 0.2 * rx:
                time.sleep(0.03)
                again = grab_ring(tx, ty, half) or again
            seen = again or seen
        if seen is not None:
            cal.add(mx, my, seen[0], seen[1])
            if math.hypot((seen[0] - tx) / rx, (seen[1] - ty) / ry) > 0.3:
                nx, ny = clamp(*cal.mouse_for(tx, ty))
                if brain.is_safe(*cal.ring_for(nx, ny), tracks, rx, ry):
                    winapi.mouse_move(sx + nx, sy + ny)
                    time.sleep(0.035)
                    seen = grab_ring(tx, ty, half) or seen
        if not winapi.is_foreground(self._hwnd):
            return False, seen
        # last check: never click with the ring on or near an indigo, including one that
        # popped up after we chose this target
        if seen is None:
            seen_or_target = (tx, ty)
        else:
            seen_or_target = seen
        if not brain.is_safe(*seen_or_target, tracks, rx, ry):
            return False, seen
        for bx_, by_, bw_ in fresh_bad:
            pad = 0.5 * bw_ / rx
            if math.hypot((seen_or_target[0] - bx_) / rx,
                          (seen_or_target[1] - by_) / ry) < brain.p.safety + pad:
                return False, seen
        self.human.click()
        return True, seen

    def _game_over(self, rect, board: Board | None) -> None:
        """Read the final score from the machine's display and record the round."""
        self.games_done += 1
        reads = []
        for _ in range(6):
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
                     f"{st.get('hits', 0)} hits.")
        else:
            self.log(f"Round {self.games_done} over (couldn't read the score).")
        self._emit(games_done=self.games_done, score=score or 0, propaes=[], ring=None,
                   aim=None, status="Round over", detail="",
                   result={"score": score, "time": time.time(), **st})

    # ------------------------------------------------------------------ replay
    def _play_again(self, hwnd: int, rect) -> bool:
        wait = self.human.pause_between_games() if self.games_done else 0.6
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
