"""Desktop window for the Propae Pummel bot (tkinter, ships with Python)."""
from __future__ import annotations

import os
import queue
import sys
import time
import tkinter as tk
from tkinter import font as tkfont

from . import __version__, config, winapi
from .bot import GOALS, SADDLE_SCORE, Bot, BotSettings, Snapshot

BG = "#14131a"
PANEL = "#1d1c26"
PANEL2 = "#262433"
LINE = "#322f42"
TEXT = "#ecebf2"
MUTED = "#8d89a3"
ORANGE = "#f08a3c"
ORANGE_HI = "#ffa75e"
BLUE = "#55b4ff"
GREEN = "#43c463"
RED = "#ef5a4f"

GOAL_BTNS = [
    ("1", "1", "1 game", "One 75-second round"),
    ("5", "5", "5 games", "About 8 minutes"),
    ("10", "10", "10 games", "About 15 minutes"),
    ("saddle", "50k", "Saddle", "Plays until a round scores 50,000+ (Propae Saddle K), "
                                "up to 25 rounds"),
]
KIND_COLORS = {"brown": "#a5795a", "lavender": "#c59bd6", "gold": "#f6d230",
               "lightblue": "#a9d8ff", "indigo": "#ef5a4f", "king": "#43c463"}


def resource(name: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.join(os.path.dirname(__file__), ".."))
    return os.path.join(base, "assets", name)


class PillButton(tk.Canvas):
    """Rounded, colour-controlled button (tk buttons can't be styled on Windows)."""

    def __init__(self, master, text, command, w=120, h=40, fill=PANEL2, fg=TEXT,
                 hover=None, font=None, radius=12):
        super().__init__(master, width=w, height=h, bg=master["bg"], highlightthickness=0,
                         cursor="hand2")
        self.command, self.w, self.h, self.r = command, w, h, radius
        self.fill, self.fg, self.hover = fill, fg, hover or fill
        self.font = font
        self.text = text
        self.sub = None
        self._draw(self.fill)
        self.bind("<Enter>", lambda e: self._draw(self.hover))
        self.bind("<Leave>", lambda e: self._draw(self.fill))
        self.bind("<Button-1>", lambda e: self.command())

    def configure_look(self, text=None, fill=None, fg=None, hover=None, sub=None):
        if text is not None:
            self.text = text
        if fill is not None:
            self.fill = fill
        if fg is not None:
            self.fg = fg
        if hover is not None:
            self.hover = hover
        self.sub = sub
        self._draw(self.fill)

    def _draw(self, color):
        self.delete("all")
        w, h, r = self.w, self.h, self.r
        pts = [r, 0, w - r, 0, w, 0, w, r, w, h - r, w, h, w - r, h, r, h, 0, h, 0, h - r,
               0, r, 0, 0]
        self.create_polygon(pts, smooth=True, fill=color, outline="")
        if self.sub:
            self.create_text(w / 2, h / 2 - 8, text=self.text, fill=self.fg, font=self.font)
            self.create_text(w / 2, h / 2 + 12, text=self.sub, fill=self.fg,
                             font=("Segoe UI", 8))
        else:
            self.create_text(w / 2, h / 2, text=self.text, fill=self.fg, font=self.font)


class App:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("Propae Pummel Bot")
        self.root.configure(bg=BG)
        self.root.resizable(False, False)
        try:
            self.root.iconbitmap(resource("icon.ico"))
        except tk.TclError:
            pass

        self.f_title = tkfont.Font(family="Segoe UI Semibold", size=17)
        self.f_h = tkfont.Font(family="Segoe UI Semibold", size=10)
        self.f_body = tkfont.Font(family="Segoe UI", size=10)
        self.f_small = tkfont.Font(family="Segoe UI", size=9)
        self.f_big = tkfont.Font(family="Segoe UI Semibold", size=26)
        self.f_btn = tkfont.Font(family="Segoe UI Semibold", size=12)

        s = config.load_settings()
        self.goal = tk.StringVar(value=s["goal"] if s["goal"] in GOALS else "saddle")
        self.auto = tk.BooleanVar(value=s["auto_replay"])
        self.human = tk.BooleanVar(value=s["humanize"])

        self.q: queue.Queue = queue.Queue(maxsize=400)
        self.bot: Bot | None = None
        self._f8_was_down = False
        self.history = config.load_history()

        self._build()
        self._select_goal(self.goal.get())
        self._refresh_history()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(40, self._tick)

    # ------------------------------------------------------------------ layout
    def _card(self, parent, title=None):
        f = tk.Frame(parent, bg=PANEL, highlightbackground=LINE, highlightthickness=1)
        if title:
            tk.Label(f, text=title.upper(), bg=PANEL, fg=MUTED, font=self.f_small,
                     anchor="w").pack(fill="x", padx=14, pady=(10, 2))
        return f

    def _build(self) -> None:
        r = self.root
        head = tk.Frame(r, bg=BG)
        head.pack(fill="x", padx=18, pady=(16, 8))
        tk.Label(head, text="Propae Pummel Bot", bg=BG, fg=ORANGE,
                 font=self.f_title).pack(side="left")
        tk.Label(head, text=f"  v{__version__} - Atlanthian Arcade", bg=BG, fg=MUTED,
                 font=self.f_small).pack(side="left", pady=(8, 0))
        self.pill = tk.Label(head, text="  Idle  ", bg=PANEL2, fg=MUTED, font=self.f_h,
                             padx=10, pady=3)
        self.pill.pack(side="right")

        body = tk.Frame(r, bg=BG)
        body.pack(fill="both", padx=18)
        left = tk.Frame(body, bg=BG)
        left.pack(side="left", fill="y")
        right = tk.Frame(body, bg=BG)
        right.pack(side="left", fill="both", padx=(14, 0))

        # --- goal
        goal = self._card(left, "Goal")
        goal.pack(fill="x")
        row = tk.Frame(goal, bg=PANEL)
        row.pack(padx=12, pady=(4, 4))
        self.goal_btns = {}
        for key, label, tag, _ in GOAL_BTNS:
            b = PillButton(row, label, lambda v=key: self._select_goal(v), w=78, h=52,
                           font=self.f_btn)
            b.pack(side="left", padx=3)
            self.goal_btns[key] = (b, tag)
        self.goal_note = tk.Label(goal, text="", bg=PANEL, fg=MUTED, font=self.f_small,
                                  anchor="w", justify="left", wraplength=320)
        self.goal_note.pack(fill="x", padx=14, pady=(0, 12))

        # --- options
        opt = self._card(left, "Session")
        opt.pack(fill="x", pady=(10, 0))
        self._check(opt, self.auto, "Auto click Play Again", "Each round costs 250 Loomicoins")
        self._check(opt, self.human, "Play like a human",
                    "Curved mouse flicks, varied timing, breaks between rounds")
        tk.Frame(opt, bg=PANEL, height=8).pack()

        # --- start
        self.start_btn = PillButton(left, "Start   (F8)", self._toggle, w=344, h=54,
                                    fill=ORANGE, fg="#1f0e00", hover=ORANGE_HI,
                                    font=self.f_btn, radius=16)
        self.start_btn.pack(pady=(12, 0))

        # --- how to
        how = self._card(left, "How to use")
        how.pack(fill="x", pady=(12, 0))
        steps = ("1.  Open Roblox in a window and go to the Propae\n"
                 "     Pummel machines in the Atlanthian Arcade.\n"
                 "2.  Press Start (or F8) here.\n"
                 "3.  Press E at a machine to play. The bot takes over\n"
                 "     when the board appears. Keep Roblox focused\n"
                 "     and don't touch the mouse while it plays.\n"
                 "4.  F8 stops instantly at any time.")
        tk.Label(how, text=steps, bg=PANEL, fg=TEXT, font=self.f_small, justify="left",
                 anchor="w").pack(fill="x", padx=14, pady=(2, 12))

        # --- live view
        live = self._card(right, "Live view")
        live.pack(fill="x")
        top = tk.Frame(live, bg=PANEL)
        top.pack(padx=14, pady=(4, 12))
        self.cw, self.ch = 210, 150
        self.canvas = tk.Canvas(top, width=self.cw, height=self.ch, bg=PANEL,
                                highlightthickness=0)
        self.canvas.pack(side="left")
        stats = tk.Frame(top, bg=PANEL)
        stats.pack(side="left", padx=(14, 0), fill="y")
        tk.Label(stats, text="SCORE", bg=PANEL, fg=MUTED, font=self.f_small).pack(anchor="w")
        self.score_lbl = tk.Label(stats, text="-", bg=PANEL, fg=TEXT, font=self.f_big)
        self.score_lbl.pack(anchor="w")
        self.prog = tk.Canvas(stats, width=120, height=8, bg=PANEL2, highlightthickness=0)
        self.prog.pack(anchor="w", pady=(0, 8))
        self.stat_lbls = {}
        for key, label in (("hits", "Hits"), ("dodged", "-200 dodged"), ("kings", "Kings"),
                           ("games", "Rounds")):
            fr = tk.Frame(stats, bg=PANEL)
            fr.pack(anchor="w", fill="x", pady=1)
            tk.Label(fr, text=label, bg=PANEL, fg=MUTED, font=self.f_small, width=10,
                     anchor="w").pack(side="left")
            v = tk.Label(fr, text="-", bg=PANEL, fg=TEXT, font=self.f_small, anchor="w")
            v.pack(side="left")
            self.stat_lbls[key] = v
        self.detail = tk.Label(live, text="Press Start when you're at the arcade.", bg=PANEL,
                               fg=MUTED, font=self.f_small, anchor="w", justify="left",
                               wraplength=360)
        self.detail.pack(fill="x", padx=14, pady=(0, 12))

        # --- history
        hist = self._card(right, "Your record")
        hist.pack(fill="x", pady=(10, 0))
        self.hist_lbl = tk.Label(hist, text="", bg=PANEL, fg=TEXT, font=self.f_body,
                                 justify="left", anchor="w")
        self.hist_lbl.pack(fill="x", padx=14, pady=(2, 12))

        # --- log
        logc = self._card(right, "Activity")
        logc.pack(fill="both", pady=(10, 0))
        self.log = tk.Text(logc, height=7, width=50, bg=PANEL, fg=TEXT, relief="flat",
                           font=("Consolas", 9), wrap="word", state="disabled",
                           highlightthickness=0)
        self.log.pack(fill="both", padx=12, pady=(2, 12))

        tk.Label(r, text="F8 = start / stop from anywhere   -   use at your own risk "
                         "(Roblox rules forbid automation)",
                 bg=BG, fg=MUTED, font=self.f_small).pack(pady=(10, 12))
        self._draw_board([], False)

    def _check(self, parent, var, text, sub):
        f = tk.Frame(parent, bg=PANEL)
        f.pack(fill="x", padx=10, pady=(6, 0))
        cb = tk.Checkbutton(f, variable=var, bg=PANEL, activebackground=PANEL,
                            selectcolor=PANEL2, fg=TEXT, activeforeground=TEXT,
                            text=text, font=self.f_body, anchor="w", cursor="hand2",
                            command=self._save)
        cb.pack(fill="x")
        tk.Label(f, text=sub, bg=PANEL, fg=MUTED, font=self.f_small, anchor="w").pack(
            fill="x", padx=(26, 0))

    # ------------------------------------------------------------------ actions
    def _select_goal(self, key: str) -> None:
        self.goal.set(key)
        for v, (b, tag) in self.goal_btns.items():
            on = v == key
            b.configure_look(fill=ORANGE if on else PANEL2, fg="#1f0e00" if on else TEXT,
                             hover=ORANGE_HI if on else LINE, sub=tag)
        note = next(n for k, _, _, n in GOAL_BTNS if k == key)
        self.goal_note.configure(text=note)
        self._save()

    def _save(self) -> None:
        config.save_settings({"goal": self.goal.get(), "auto_replay": self.auto.get(),
                              "humanize": self.human.get()})

    def _toggle(self) -> None:
        if self.bot and self.bot.is_alive():
            self.bot.stop()
            self._add_log(time.strftime("%H:%M:%S  ") + "Stopping...")
            return
        self._save()
        s = config.load_settings()
        self.bot = Bot(BotSettings(s["goal"], s["auto_replay"], s["humanize"]), self.q)
        self.bot.start()
        self.start_btn.configure_look(text="Stop   (F8)", fill=RED, fg="white", hover="#ff7a70")

    def _on_close(self) -> None:
        if self.bot and self.bot.is_alive():
            self.bot.stop()
            self.bot.join(timeout=1.5)
        winapi.release_all_keys()
        self.root.destroy()

    # ------------------------------------------------------------------ updates
    def _tick(self) -> None:
        down = winapi.key_down_now(winapi.VK_F8)
        if down and not self._f8_was_down:
            self._toggle()
        self._f8_was_down = down

        latest = None
        while True:
            try:
                s = self.q.get_nowait()
            except queue.Empty:
                break
            if s.log:
                self._add_log(s.log)
            if s.result:
                self.history = config.add_history(s.result)
                self._refresh_history()
            latest = s
        if latest:
            self._render(latest)
        if self.bot and not self.bot.is_alive() and self.start_btn.fill == RED:
            self.start_btn.configure_look(text="Start   (F8)", fill=ORANGE, fg="#1f0e00",
                                          hover=ORANGE_HI)
        self.root.after(40, self._tick)

    def _render(self, s: Snapshot) -> None:
        color = {"Playing": GREEN, "Done": ORANGE}.get(s.status, BLUE)
        if not s.running:
            color = MUTED
        if s.status.startswith("Paused") or s.status.startswith("Waiting for Roblox"):
            color = RED
        self.pill.configure(text=f"  {s.status}  ", fg=color)
        if s.detail or not s.running:
            self.detail.configure(text=s.detail or "Press Start when you're at the arcade.")
        if s.big_hammer and s.status == "Playing":
            self.detail.configure(text="King hit - big hammer! Sweeping up Propaes.")
        self.score_lbl.configure(text=f"{s.score:,}" if s.score else "-",
                                 fg=ORANGE if s.score >= SADDLE_SCORE else TEXT)
        self.stat_lbls["hits"].configure(text=f"{s.hits}  ({s.swings} swings)"
                                         if s.swings else "-")
        self.stat_lbls["dodged"].configure(text=str(s.dodged) if s.swings else "-")
        self.stat_lbls["kings"].configure(text=str(s.kings) if s.swings else "-")
        self.stat_lbls["games"].configure(text=f"{s.games_done} / {s.games_total}")
        self.prog.delete("all")
        frac = min(1.0, s.score / SADDLE_SCORE) if s.score else 0
        self.prog.create_rectangle(0, 0, 120 * frac, 8, fill=ORANGE, outline="")
        self._draw_board(s.propaes, s.big_hammer)

    def _draw_board(self, propaes, big) -> None:
        cv, w, h = self.canvas, self.cw, self.ch
        cv.delete("all")
        pad = 8
        cx, cy, ax, ay = w / 2, h / 2, w / 2 - pad, h / 2 - pad
        cv.create_oval(cx - ax - 4, cy - ay - 4, cx + ax + 4, cy + ay + 4, fill="#3fb6ff",
                       outline="")
        cv.create_oval(cx - ax, cy - ay, cx + ax, cy + ay, fill="#0b0b10",
                       outline="#2a2a35")
        r = 9 if big else 6
        for nx, ny, kind in propaes:
            x, y = cx + nx * ax, cy + ny * ay
            col = KIND_COLORS.get(kind, TEXT)
            if kind == "indigo":
                cv.create_line(x - r, y - r, x + r, y + r, fill=col, width=3)
                cv.create_line(x - r, y + r, x + r, y - r, fill=col, width=3)
            else:
                cv.create_oval(x - r, y - r, x + r, y + r, fill=col, outline="")

    def _refresh_history(self) -> None:
        h = [e for e in self.history if e.get("score") is not None]
        if not self.history:
            self.hist_lbl.configure(text="No rounds yet.")
            return
        best = max((e["score"] for e in h), default=0)
        tix = sum(e["score"] // 1000 for e in h)
        saddle = ("unlocked - buy it in the Tix shop (1000 Tix)" if best >= SADDLE_SCORE
                  else f"need {SADDLE_SCORE - best:,} more points" if best else "-")
        self.hist_lbl.configure(
            text=f"Best score: {best:,}     Rounds: {len(self.history)}     "
                 f"Tix earned: ~{tix:,}\nPropae Saddle K: {saddle}")

    def _add_log(self, line: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    App().run()
