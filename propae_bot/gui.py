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
from .brain import BrainParams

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
SAFETY = BrainParams().safety  # the -200 keep-out, drawn on the map
BEAKS = {"brown": "#f06e1e", "king": "#f06e1e", "lightblue": "#5a8cff", "gold": "#e0a800"}
LABELS = {"brown": "100", "lavender": "250", "gold": "gold", "lightblue": "750",
          "king": "KING"}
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
                 "3.  Press F at a machine to play. The bot takes over\n"
                 "     when the board appears. Keep Roblox focused\n"
                 "     and don't touch the mouse while it plays.\n"
                 "4.  F8 stops instantly at any time.")
        tk.Label(how, text=steps, bg=PANEL, fg=TEXT, font=self.f_small, justify="left",
                 anchor="w").pack(fill="x", padx=14, pady=(2, 12))

        # --- live view: top-down map of the arena
        live = self._card(right, "Live view - top down")
        live.pack(fill="x")
        top = tk.Frame(live, bg=PANEL)
        top.pack(padx=14, pady=(4, 6))
        self.cs = 300
        self.canvas = tk.Canvas(top, width=self.cs, height=self.cs, bg=PANEL,
                                highlightthickness=0)
        self.canvas.pack(side="left")
        stats = tk.Frame(top, bg=PANEL)
        stats.pack(side="left", padx=(16, 0), fill="y")
        tk.Label(stats, text="SCORE", bg=PANEL, fg=MUTED, font=self.f_small).pack(anchor="w")
        self.score_lbl = tk.Label(stats, text="-", bg=PANEL, fg=TEXT, font=self.f_big)
        self.score_lbl.pack(anchor="w")
        self.prog = tk.Canvas(stats, width=150, height=8, bg=PANEL2, highlightthickness=0)
        self.prog.pack(anchor="w", pady=(0, 2))
        self.prog_lbl = tk.Label(stats, text="50,000 for the saddle", bg=PANEL, fg=MUTED,
                                 font=self.f_small)
        self.prog_lbl.pack(anchor="w", pady=(0, 10))
        self.stat_lbls = {}
        for key, label in (("hits", "Hits"), ("aim", "Aim"), ("dodged", "-200 dodged"),
                           ("kings", "Kings hit"), ("games", "Rounds")):
            fr = tk.Frame(stats, bg=PANEL)
            fr.pack(anchor="w", fill="x", pady=2)
            tk.Label(fr, text=label, bg=PANEL, fg=MUTED, font=self.f_small, width=10,
                     anchor="w").pack(side="left")
            v = tk.Label(fr, text="-", bg=PANEL, fg=TEXT, font=self.f_small, anchor="w")
            v.pack(side="left")
            self.stat_lbls[key] = v
        self.hammer_lbl = tk.Label(stats, text="", bg=PANEL, fg=GREEN, font=self.f_h)
        self.hammer_lbl.pack(anchor="w", pady=(10, 0))
        legend = tk.Canvas(live, width=self.cs + 170, height=22, bg=PANEL, highlightthickness=0)
        legend.pack(padx=14, anchor="w")
        x = 4
        for kind, txt in (("brown", "+100"), ("lavender", "+250"), ("gold", "+200-1000"),
                          ("lightblue", "+750"), ("king", "King"), ("indigo", "-200 avoid")):
            legend.create_oval(x, 6, x + 11, 17, fill=KIND_COLORS[kind], outline="")
            legend.create_text(x + 15, 11, text=txt, anchor="w", fill=MUTED,
                               font=("Segoe UI", 8))
            x += 22 + len(txt) * 6
        self.detail = tk.Label(live, text="Press Start when you're at the arcade.", bg=PANEL,
                               fg=MUTED, font=self.f_small, anchor="w", justify="left",
                               wraplength=460)
        self.detail.pack(fill="x", padx=14, pady=(4, 12))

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
        self._draw_board([])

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
        if s.status.startswith(("Paused", "Waiting for Roblox", "Roblox disconnected")):
            color = RED
        self.pill.configure(text=f"  {s.status}  ", fg=color)
        if s.detail or not s.running:
            self.detail.configure(text=s.detail or "Press Start when you're at the arcade.")
        self.score_lbl.configure(text=f"{s.score:,}" if s.score else "-",
                                 fg=ORANGE if s.score >= SADDLE_SCORE else TEXT)
        live = s.swings > 0
        self.stat_lbls["hits"].configure(text=f"{s.hits}  of {s.swings} swings" if live else "-")
        if live:
            e = s.aim_error
            if e < 0.35:
                word, col = "on target", GREEN
            elif e < 0.7:
                word, col = "close", ORANGE
            else:
                word, col = "learning...", RED
            self.stat_lbls["aim"].configure(text=word, fg=col)
        else:
            self.stat_lbls["aim"].configure(text="-", fg=TEXT)
        self.stat_lbls["dodged"].configure(text=str(s.dodged) if live else "-")
        self.stat_lbls["kings"].configure(text=str(s.kings) if live else "-")
        self.stat_lbls["games"].configure(text=f"{s.games_done} / {s.games_total}")
        self.hammer_lbl.configure(text="BIG HAMMER!" if s.big_hammer else "")
        self.prog.delete("all")
        frac = min(1.0, s.score / SADDLE_SCORE) if s.score else 0
        self.prog.create_rectangle(0, 0, 150 * frac, 8, fill=ORANGE, outline="")
        self._draw_board(s.propaes, s.ring, s.aim, s.big_hammer)

    # ------------------------------------------------------------------ arena
    def _draw_board(self, propaes, ring=None, aim=None, big=False) -> None:
        """Top-down arena. The game camera looks at the round floor from an angle, so the
        bot's board coordinates (-1..1 across the screen ellipse) are a top-down circle."""
        cv, S = self.canvas, self.cs
        cv.delete("all")
        c = S / 2
        R = S / 2 - 12

        def P(nx, ny):
            return c + nx * R, c + ny * R

        # floor + glowing rim
        cv.create_oval(c - R - 9, c - R - 9, c + R + 9, c + R + 9, fill="#0f3550", outline="")
        cv.create_oval(c - R - 6, c - R - 6, c + R + 6, c + R + 6, fill="#3fb6ff", outline="")
        cv.create_oval(c - R, c - R, c + R, c + R, fill="#0b0b10", outline="#1d2a38")
        for k in (0.33, 0.66):
            cv.create_oval(c - R * k, c - R * k, c + R * k, c + R * k, outline="#171a24")
        cv.create_text(c, c + R - 2, text="camera side", fill="#2a5672", font=("Segoe UI", 7),
                       anchor="s")

        ring_r = (ring[2] if ring else 0.10) * R
        # no-go zones round the -200 Propaes (the same keep-out the bot uses)
        for nx, ny, kind in propaes:
            if kind == "indigo":
                x, y = P(nx, ny)
                z = ring_r * (SAFETY + 0.35)
                cv.create_oval(x - z, y - z, x + z, y + z, fill="#5a1d1d", outline="#ef5a4f",
                               stipple="gray50", dash=(3, 3))
        # aim line from the hammer to the next target
        if ring and aim:
            x0, y0 = P(ring[0], ring[1])
            x1, y1 = P(*aim)
            cv.create_line(x0, y0, x1, y1, fill="#43c463", dash=(4, 4))
            cv.create_line(x1 - 6, y1, x1 + 6, y1, fill="#9dffb4")
            cv.create_line(x1, y1 - 6, x1, y1 + 6, fill="#9dffb4")
        # Propaes seen from above
        for nx, ny, kind in sorted(propaes, key=lambda p: p[1]):
            x, y = P(nx, ny)
            self._propae(x, y, kind)
        # the hammer: its ring on the floor and the head above it
        if ring:
            x, y = P(ring[0], ring[1])
            if big:
                cv.create_oval(x - ring_r - 4, y - ring_r - 4, x + ring_r + 4, y + ring_r + 4,
                               outline="#1f5f2d", width=6)
            cv.create_oval(x - ring_r, y - ring_r, x + ring_r, y + ring_r, outline="#43c463",
                           width=4 if big else 2)
            h = max(5, ring_r * 0.45)
            cv.create_line(x, y + h * 0.6, x, y + h * 2.2, fill="#55586a", width=3)
            cv.create_rectangle(x - h, y - h * 0.6, x + h, y + h * 0.6, fill="#2b2d38",
                                outline="#55586a")

    def _propae(self, x, y, kind):
        cv = self.canvas
        col = KIND_COLORS.get(kind, TEXT)
        r = 11 if kind == "king" else 8
        if kind == "indigo":
            cv.create_oval(x - r, y - r, x + r, y + r, fill="#2d2a7a", outline="#ef5a4f",
                           width=2)
            cv.create_line(x - 5, y - 5, x + 5, y + 5, fill="#ef5a4f", width=2)
            cv.create_line(x - 5, y + 5, x + 5, y - 5, fill="#ef5a4f", width=2)
            return
        cv.create_oval(x - r, y - r, x + r, y + r, fill=col, outline="")
        for ex in (-0.38, 0.38):  # eyes
            cv.create_oval(x + ex * r - 2.5, y - 4, x + ex * r + 2.5, y + 1, fill="white",
                           outline="")
        beak = BEAKS.get(kind, "#ffffff")
        cv.create_oval(x - 2, y + 1, x + 2, y + r + 3, fill=beak, outline="")
        if kind == "king":  # crown
            cv.create_polygon(x - 8, y - r + 1, x - 8, y - r - 7, x - 4, y - r - 3, x,
                              y - r - 9, x + 4, y - r - 3, x + 8, y - r - 7, x + 8,
                              y - r + 1, fill="#f6d230", outline="#c48a00")
        label = LABELS.get(kind, "")
        cv.create_text(x, y + r + 9, text=label, fill=col, font=("Segoe UI", 7, "bold"))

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
