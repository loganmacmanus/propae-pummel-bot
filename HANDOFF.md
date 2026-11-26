# Handoff: Loomian Legacy arcade bots

This file is for whoever builds the next arcade bot, whether a person or a fresh Claude session. It covers what the Zuelooong bot does, which parts can be reused, what we learned the hard way, and a starting plan for the other three arcade games.

Repo: https://github.com/loganmacmanus/zuelooong-bot (private) · Release: v1.0.0 (`ZuelongBot.exe`)

---

## 1. Status of the Zuelooong bot

| Item | State |
|---|---|
| Planner (Hamiltonian cycle + safe shortcuts) | 1000/1000 simulated games reach Level 250 |
| Vision + tracker | Verified on the owner's 57 s recording (results matched the on-screen LV 3 and LV 11), also at 60% window size |
| Full bot loop | Dry-run against the recording in real time: no errors, game over detected, Play Again button found |
| Desktop app + exe + desktop shortcut | Built and launches |
| **Live test inside Roblox** | **Not done yet.** Still unknown: whether Roblox accepts the SendInput scan codes, the top snake speed at Level 50+, and Tix payout per level |

If the live test fails, check in this order:
1. **The keys don't register.** Confirm Roblox is the foreground window. Then try sending the key-down earlier or holding it longer (`human.py` → `hold_ms`).
2. **The bot reports "Turn not taken" often.** The press is landing after the tick. Lower `reaction` in `HumanProfile` or raise the safety margin in `Humanizer.press_offset`.
3. **The board isn't found.** The UI colors may differ from the recording. Re-sample them (section 4) and update the constants at the top of `vision.py`.

---

## 2. Arcade facts (from the Loomian Legacy wiki, Atlanthian Arcade page)

The Atlanthian Arcade is in Atlanthian City, Entertainment District. The games are on the bottom floor and the Tix shop is on the top floor. Each game costs **Loomicoins (₺)** to play and pays out **Tix**.

| Game | Cost | Tix payout | Style | Saddle unlock |
|---|---|---|---|---|
| **Zuelooong** (done) | ₺100 | Scales with level | Snake, 16×16, max Level 250 | Zuelong Saddle L: Level 100+ |
| **Disc Drop** | ₺250 | 1 per 500 score | Match-3 (swap discs, lines of 3+) | Ace Disc Saddle: 500,000 · Expert Disc Saddle: 999,999 (max) |
| **Dodgy Dobo** | ₺100 | 1 per point | Flappy Bird | Dobo Saddle D: score 100+ |
| **Propae Pummel** | ₺250 | 1 per 1,000 score | Whack-a-mole, 1 min 15 s | Propae Saddle K: 50,000+ |

Each saddle costs 1000 Tix in the shop once it's unlocked. You can also buy Tix directly at 100 R$ for 3000.

**Disc Drop details.** The game ends at 999,999 points, when you quit, or when no move can clear any discs.
- *Ace Disc* matched with 2 like discs clears its whole row or column, or both if it matches both ways.
- *Barblast Disc* matched clears the 8 discs around it.
- The bigger the match and the more chain combos, the more points.
- A separate glitched machine behind the Arcade Key door has Elephage discs. Matching 3 of them starts an Elephage battle, and these discs show up once per 10,000 points.

**Dodgy Dobo details.** You get 1 point per obstacle passed, and you die on touching the ground or an obstacle. The background changes every 20 points (icy cave → red cave → ocean → lush cave → volcano) and cycles back to the start after 100. **Vision must not rely on background colors.**

**Propae Pummel details.** You hit Propaes before they sink back down.
- Points by Propae type: +100, +250, +500, +750, and +200/+300/+400/+500/+1,000 for gold. One type is −200, so **never hit that one**.
- After 4 gold hits, a King Propae spawns in the center. Hitting it makes the hammer much bigger for a short time. If it's missed, every gold hit after that spawns another King.

---

## 3. Reusable code (copy these into the next project)

| File | Reuse as-is? | What it gives you |
|---|---|---|
| `zuelong_bot/winapi.py` | **Yes** | Finds the Roblox window (title `"Roblox"`), gets the client rect, checks foreground, sends **scan-code** keys (`SCAN` map: add keys as needed), absolute mouse moves/clicks, global F8 polling, DPI awareness, 1 ms timer, `precise_sleep_until` |
| `zuelong_bot/human.py` | **Yes** (tune it) | Log-normal reaction delay clamped to a deadline, key-hold times, curved bezier mouse with overshoot, break schedule |
| `zuelong_bot/config.py` | **Yes** (rename folder) | Settings + history JSON in `%APPDATA%\<App>` |
| `zuelong_bot/gui.py` | Template | Dark tkinter UI: `PillButton`, cards, goal selector, live canvas, stats, log, F8 toggle, queue-based updates from the bot thread |
| `zuelong_bot/bot.py` | Pattern | Bot thread with an outer state machine (wait for window → wait for board → play → game over → Play Again) and a tight inner capture loop with a scheduled key-event queue |
| `zuelong_bot/vision.py` | Partly | `find_board` (find a colored border via row/column projections, then refine), `find_play_again` (blue button search), `board_signature` + `changed_pixels` (detect frame changes) |
| `tools/replay_video.py`, `tests/dryrun_bot.py` | **Yes** (the method) | Test vision and the whole bot loop against a recording, with no Roblox needed |
| `build.ps1`, `tools/make_icon.py` | **Yes** | One-file windowed exe with icon + desktop shortcut |

**Suggested next step:** pull the shared parts (`winapi`, `human`, `config`, the GUI shell and the bot thread skeleton) into a shared package like `arcade_common/`. Then each game only needs its own `vision`, `brain` and `rules`. Maybe even one app with a game picker.

---

## 4. How we built it (repeat this for each game)

1. **Get a recording from the owner.** Use 1920×1080 at 60 fps, Roblox windowed, covering the start screen, gameplay and game over. The Zuelooong one was a 57 s `.mkv`. Ask about controls and input buffering too.
2. **Extract frames with OpenCV.** `cv2.VideoCapture`, one frame every N, saved at half size for viewing. Look at the start, mid-game and game over.
3. **Measure the board.** Make a mask of the border color, then use row/column projections for the outer and inner edges. Look at the intensity profile for grid lines; Zuelooong's cells are 935/16 ≈ 58.4 px.
4. **Sample exact colors (BGR)** for the border while playing and after game over, empty cells, sprites, and buttons. Put them as constants at the top of `vision.py`.
5. **Find the tick signal.** Count changed pixels between consecutive frames. Zuelooong jumps in exactly one frame per move and is otherwise frozen, which made detecting moves trivial and very reliable. Check whether the new game behaves the same way.
6. **Write a simulator** with the same rules, then prove the strategy offline over thousands of seeded runs before touching Roblox.
7. **Replay the recording through vision + tracker.** Compare against what's on screen (the level shown at game over). Repeat at a smaller scale (`--scale=0.6`) to cover smaller windows.
8. **Dry-run the real bot loop** against the recording with fake winapi functions (`tests/dryrun_bot.py`).
9. **Build the GUI, exe and shortcut,** then commit, release, and do a live test.

---

## 5. Gotchas we hit (don't relearn these)

**Vision and timing**
- **Corners aren't covered.** The snake body is drawn as a smooth curve, so a cell's center isn't covered at corners. Don't rely on per-cell occupancy for the body; model it from the rules and use vision for *when* things happen and *where the head went*.
- **The fruit hides the head.** When the head enters the fruit cell, the change looks small. The proof is the fruit vanishing that same frame, so use that.
- **Fruit moves in the eat frame.** When the head eats, the fruit relocates in the same frame. Process the move *before* updating the fruit position, or eats get missed.
- **Two ways a game starts.** Sometimes the board appears empty and the snake spawns about 0.5 s later. Sometimes the snake is already there. Either way there's about 0.77 s from board appearance to the first move. Start tracking only when exactly the start cell is occupied, and poll quickly while the board is empty.
- **The cursor shows in recordings.** It caused small frame-diff noise of about 0.1% of pixels. The move threshold is 0.4%. A live `mss` capture doesn't include the cursor.
- **Capture only the board** (plus a one-cell margin) during play for speed. Grab the full client area only while searching for the board.
- **Don't detect Play Again at a fixed point.** Search the area left of the board for the button color, which survives layout and scale changes.

**Input**
- **Use scan codes.** Roblox needs scan codes (`KEYEVENTF_SCANCODE`); virtual-key codes can be ignored. W=0x11, A=0x1E, S=0x1F, D=0x20.
- **Never leave a key stuck down.** When rescheduling a key press, send any pending key-ups first. Release all keys on stop, pause and exit.
- **Pause when Roblox isn't focused.** Only send input when Roblox is the foreground window; otherwise pause and say so in the UI.
- **Keep human jitter inside the deadline.** All humanization is clamped to `period − latency − margin`. Human-like must never mean missing an input.

**Python, build and environment**
- **Python 3.15 works** with numpy 2.5.5, mss 10.2.0, pillow 13.0.0, pyinstaller 6.22.3 and opencv-python 5.1.0.95 (dev only). tkinter (Tk 9.0) is built in, so no PySide6 is needed.
- **Create `mss` in the thread that uses it** (`with mss.mss()` inside `run()`).
- **A one-file PyInstaller exe runs as 2 processes.** Kill both when testing (`Get-Process ZuelongBot | Stop-Process`).
- **Windows PowerShell 5.1 adds a UTF-8 BOM** with `Out-File -Encoding utf8`. That put an invisible character at the start of the GitHub release notes. Write with `New-Object Text.UTF8Encoding $false`.
- **Git and the GitHub CLI** are installed by winget at `C:\Program Files\Git\cmd` and `C:\Program Files\GitHub CLI`. Add them to PATH in each new shell.
- **GitHub sign-in:** the interactive `gh auth login` prompt didn't accept keypresses in the Claude app's terminal panel. What worked was running `gh auth login --web` in the background, reading the one-time code from its output, and approving it at github.com/login/device in Chrome. gh is now signed in as `loganmacmanus`.
- **Privacy rules for the repo:**
  - Keep it private.
  - Commit with the GitHub no-reply email; this repo uses a local `git config` set to the `…@users.noreply.github.com` address.
  - Never commit recordings: `.gitignore` blocks `*.mkv`/`*.mp4`/images because they show usernames and chat.
  - Never commit `dist/` or `build/`.
  - Ship the exe as a Release asset with its SHA-256 in the notes.

---

## 6. Starting plans for the other games

### Dodgy Dobo (Flappy Bird): easiest next target
- **Goal options:** 100 (saddle), plus maybe 150 and 200. Each point is 1 Tix, so long runs pay well.
- **Vision:** find the Dobo's height and the next gap's top and bottom edges. Detect obstacles by shape or edges, not color, because the backgrounds change every 20 points.
- **Control:** a flap key or click (confirm which from the recording). Use a physics model: measure gravity and flap impulse from the recording by tracking the Dobo's y-position over frames, then flap when the predicted path drops below the gap's safe band.
- **Risk:** the game is continuous, not tick-based, so control-loop latency matters. Measure the capture → input delay; aim for under 20 ms.
- **Need from owner:** a recording with several passes, especially 0 → 25 to cover a background change, and the flap control.

### Propae Pummel (whack-a-mole)
- **Goal options:** 50,000 (saddle), or "max score".
- **Vision:** classify each Propae by color/sprite into its point value, and **always skip the −200 one**. Watch for the King Propae in the center.
- **Strategy:** greedy by value ÷ travel time for the hammer. Always hit gold Propaes to trigger the King, and grab the King quickly (the bigger hammer catches several at once).
- **Control:** mouse aim + click. Reuse `human.move_and_click`, but use a faster profile; the full-length curve is too slow here.
- **Need from owner:** a recording of a full 75 s round including a King spawn, and whether the hammer follows the mouse or uses keys.

### Disc Drop (match-3): hardest
- **Goal options:** 500,000 (Ace saddle) or 999,999 (Expert saddle). These are long games.
- **Vision:** grid of disc types (sample a color/sprite signature per type, including Ace and Barblast). Detect when the board settles before reading it.
- **Strategy:** search every possible swap, simulate the clears, gravity and cascades, and score each move. Prefer moves that clear Ace/Barblast discs and set up combos, and do a lookahead or Monte-Carlo over unknown refills. Avoid states with no moves left, because the game ends there.
- **Control:** mouse drag or two clicks per swap (confirm which).
- **Need from owner:** a recording, the grid size, how swaps work, and ideally a few clear board screenshots.

---

## 7. Owner preferences (carry these over)

- **Goal presets** as buttons, like 100 / 110 / 200 / 250 here.
- **"Play like a human"** on by default.
- **A real Windows app** with a desktop icon.
- **Python 3.15.**
- **Private GitHub repo** with nothing personal in it, plus a Release with the exe.
- **Plain-language descriptions** on GitHub.

---

## 8. Propae Pummel bot (built 2026-11-25)

Repo: https://github.com/loganmacmanus/propae-pummel-bot (private) · Release: v1.5.0 (`PropaeBot.exe`)

| Item | State |
|---|---|
| Vision (board, 5 Propae kinds + King, hammer ring, Play Again, 7-segment score) | Checked on the owner's 80 s recording at 100% and 60% window size (`tests/test_video_frames.py`) |
| Swing choice | Never aims within 1.45 hammer radii of an indigo (−200), checked over 3,000 random boards (`tests/test_brain.py`) |
| Full bot loop | Dry-run against the recording in real time: found the game, ~3 swings/s, nearest click to an indigo 2.3 radii, final score read as 37,050 (matches the machine) |
| Desktop app + exe + desktop shortcut | Built and launches |
| Live test v1.0.0 (owner, `Videos\2026-11-25 23-40-15.mkv`) | **Failed**, fixed in v1.1.0 (below). Scored ~2,150 |
| Live test v1.1.0 (`Videos\2026-11-26 00-48-26.mkv`) | **Failed**: 5,350. Aim drifted to the left half; final score never read. Fixed in v1.2.0 (below) |
| Live test v1.2.0 (owner) | Hesitated, barely swung: the ring stopped 100+ px short of the mouse and the bot waited for it |
| Live probe (`tools/probe.py`) | **The key finding:** during a round the game locks the cursor to the window centre and puts the ring at a linear function of where the mouse was sent: ring = 0.647*mx + 322, 0.636*my + 362 (client px), 50-55 ms later, last move wins. The offset shifts ~100 px between rounds and creeps within a round |
| v1.3.0 live rounds (run by Claude via `tools/live_round.py`) | 23,150 / 24,300 / 27,750 / 25,700. Owner's own round: 37,050. Saddle needs 50,000 |
| v1.4.0 (King lock + big-hammer sweep) live rounds | 27,350 (no lock yet) / 30,050 / 36,150 / then unchanged: 39,800 / 32,100 / 35,800 (avg ~36k) |
| Open experiment | King clicks every 0.35 s instead of 0.1 s (`python -m tools.live_round <dir> king_retry=0.35`). King runs took 2-6.5 s / 8-26 swings at 0.1 s; the owner landed 4 King hits in ~1.2 s clicking every ~0.4 s, so spam may be slowing the hammer. Not run yet: Roblox idle-disconnected (20 min) during a pause |

What went wrong in the v1.0.0 live test, and the fix:
1. **"Multiple games" / slow / clicks off the board.** A blue icon in Roblox's player list (right edge) passed the Play Again check, so every 0.5 s the bot "ended the round", paused like a human between rounds (sometimes 15-45 s) and then clicked the player list. Fix: the buttons must be solid discs of button size, Play Again straight above Quit (same size, 2.3-4.2 diameters higher), seen twice in a row.
2. **Board found wrong when the hammer covers the rim.** Fix: fit a circle to every rim piece after squashing y by the fixed camera ratio (0.68); median of 5 reads at round start; never re-read mid-round.
3. **Ring landing beside the target.** The ring follows the mouse within 2-3 frames, but mouse-to-ring mapping can't be trusted blind. Fix: `aim.py` closed loop: look where the ring landed, fit ring = k*mouse + c, correct once before clicking.
4. (v1.1.0) **Aim drifted off to one side.** The ring appears on screen 50-80 ms after the mouse moves; v1.1.0 read it after 35-40 ms, learned a scale+offset from stale/mid-flight readings and diverged. Fix (v1.2.0): mouse goes straight to the target, the bot polls until the ring arrives, and only a small capped offset is learned, only from settled readings that moved away from the pre-move spot. A nudge waits for the ring to react before re-reading.
5. (v1.1.0) **Final score never read live.** OBS stretches Roblox's 1920x1017 game area (the window's title bar takes 23 px) to 1920x1080, so every recording is 6% taller than what the bot sees; the rim ratio and digit sizes measured from recordings were wrong live. Fix: rim height/width ratio measured per image (0.635 live, 0.675 in recordings); digit pitch/width from the board's *width* (0.1149 / 0.090 x half-width). Tests and the dry run now also run at the live 1017 shape.
6. (v1.1.0) **Hits over-counted** (any Propae sinking after a swing). Now only if the ring sat on it at the click and it vanished within 0.4 s.
7. (v1.2.0) **Aiming at the target itself was wrong all along.** The cursor is locked; see the probe row above. `aim.HammerMap` inverts the measured linear map, learns slopes from settled swings and the offset from the last 8 only. Propaes outside the reachable area (a thin strip at the far top) are skipped.
8. **Quick swings** (v1.3.0): once the map is trusted, click 30 ms after the move without waiting to see the ring; every 4th swing is a checked one. Hit rate stayed ~30% of swings, rate went from ~3.5 to ~4 per second.
9. **Start key is F, not E.** The bot presses F itself when it sees the "[F] Play Propae Pummel" bubble AND the red-orange PROPAE PUMMEL signs (max 3 tries).
10. **Gold under-rated.** Wiki: gold in a row pays +200/+300/+400/+500/+1000 and every 4th gold spawns the King. `brain.PRIORITY` gold = 1100, King = 4000.

Facts measured from the recording (1920×1080):
- Colours (OpenCV HSV): brown +100 H 4-21 S 38-130 V 70-165 · lavender +250 H 132-168 · lightblue +750 H 90-110, V 150+ · gold +500 H 21-35, S 170+, V 200+ · **indigo −200 H 108-132, S 95+, V 36-125** (floor is H 113 too but V ≈ 14).
- Propaes stay up ~1-1.6 s (median ~1 s); 5-6 on the floor at once, max 12.
- The green ring = mouse position on the floor, half-width ≈ 0.10 × board half-width; after a King hit it grows 2-3×.
- Round start: press **F** at the machine (₺250). Round end: blue **Play Again (₺250)** button appears above red **[Q] Quit** in a panel at the right edge.
- The cursor is hidden during play; the ring is the cursor.

**King and big hammer (owner's tip, confirmed in recordings and live):**
- 4 gold hits spawn the King at a fixed spot: (+0.03, -0.24) board half-widths/heights from the floor centre. Aim there, not at its body.
- It must be hit about 5 times *back to back* (+200, +300, +400, +500, +1,000). Hitting anything else in between resets the chain, and the King sinks after a few seconds. The wiki's "+200..+1,000 gold" values are these King hits.
- Then the hammer ring grows ~3x (0.10 -> 0.24-0.33 of the board half-width) for about 10-11 s. **No -200 Propaes spawn during it**, so the keep-out is dropped and the ring is centred on groups.
- `brain.py`: King lock (keeps hitting the King's spot every 0.1 s, even while the hammer hides it, until it's gone for 0.8 s or the big hammer starts; max 20 swings). Big hammer detected from ring size with 2-read hysteresis.
- Live: before the King lock 23-30k; with it 36,150 then 39,800 (3 Kings, 3 big hammers, ~25 s of sweeping).

Ideas for getting further (not tried yet):
- Find out whether the hammer ignores clicks during its slam animation (a cooldown). If so, clicking faster than that is wasted; time clicks to the cooldown instead.
- Log, per swing, whether the score went up (read the display more often) to measure real hit rate per target kind and distance.
- Prefer close targets more strongly; most Propaes are only up ~1 s.

If the next live test fails, check in this order:
1. **Clicks don't swing the hammer.** Confirm Roblox is focused. Try a longer `hold` in `HumanProfile`.
2. **Aim stays "learning..." in the app.** The ring isn't being found near the target: check `find_ring`'s green thresholds against a frame.
3. **Swings land on target but don't score.** The slam may happen after a delay: raise `settle` in `HumanProfile`.
4. **Hits counter stays near zero though Propaes vanish.** The tracker's 0.6 s hit window (`bot.py`) may be too short.

Test harness: `tests/dryrun_bot.py` un-stretches frames to 1017 high, paints out the recorded ring and draws a fake one where the mouse was 70 ms earlier plus a small offset, like a live game.

Live debugging: the bot appends one line per swing to `%APPDATA%\PropaeBot\swings.jsonl` (target, mouse, ring readings with ms timings, arrived/corrected, learned offset). Read it after a live test before guessing.

Gotchas from this one:
- **Integer overflow in numpy HSV.** `d * 255` overflows int16; use int32.
- **Pure-Python BFS labelling is too slow** (~30 ms). `vision.label` does union-find over horizontal runs instead (~3 ms), checked against `cv2.connectedComponents`.
- **POW! lettering is the same yellow as gold Propaes.** It is told apart by fill ratio (letters ≈ 0.3, a body ≥ 0.57) and by ignoring "gold" that appears where the bot just swung.
- **Score digits:** the last digit is always 0 (scores are multiples of 50), so the right edge of that lit 0 anchors the six digit boxes at a fixed pitch (0.884 × digit height).

### Round 2 of live tuning (2026-11-26, ~60 rounds run by Claude via `tools/live_round.py`)

Measured with new tools (all read `%APPDATA%\PropaeBot\swings.jsonl`):
- `tools/slam_probe.py`: a slam lands **~0.13 s after the click**; the hammer accepts a new click every **~0.2 s** (clicks inside that are silently ignored).
- `tools/landing.py`: the real referee. The SCORE display is read ~10x/s; a click *landed* if the score rose between its slam and the next one. (The old "Propae vanished" proxy under-counted.)
- `tools/round_stats.py`: points/second per phase (normal / King chain / big hammer), King run lengths, gold hit counts.
- `tools/accuracy.py`: older per-target proxy (kept for reference).

What changed and why (each verified live):
1. **Two loops** (`bot._play_game` + `_vision_worker`): a vision thread screenshots/tracks nonstop; the hammer loop only swings. Swing decisions use a picture a few hundredths of a second old.
2. **Cooldown-timed clicks** (`COOLDOWN = 0.205`), and the mouse stays put until the last slam has landed (`DECIDE_AFTER = 0.16`).
3. **Age limit**: never swing at a Propae up longer than 0.65 s (gold 0.8 s). Clicks at Propaes up >1.1 s landed 41%, under 0.7 s ~90-100%. This was the biggest landing gain.
4. **No "careful" (wait-to-see-the-ring) swings**: waiting lets the target age; checked clicks landed *less* (76% vs 84%). Only every 8th swing is checked, to keep the aim map current.
5. **King**: lock capped at 4 s from appearance; the red cape (`vision.find_king`) only extends the lock if it is at the King's spot (it fires falsely in ~8% of King-free frames). King clicks every 0.2 s: 100% of King clicks land; each King goes down in ~2-3 s.
6. **Gold**: priority 2500; the POW!-effect filter now uses the *normal* ring size (with the big hammer it was hiding real golds).
7. **Big hammer**: no −200s spawn, so no keep-out; ring centred on groups, whole ring counts as coverage, age limit still applies.
8. **Last-moment −200 check** before every click using the vision worker's newest tracks. Remaining −200s (~1 per 2 rounds) come from Propaes that pop up under the hammer after the click.

Results: normal-play click landing 52% -> **92-96%**; King clicks 100%. Scores of the last 12 rounds: 40,350 / 43,500 / 45,300 / 38,300 / 39,700 / 44,000 / 45,750 / 39,750 / 42,200 / 39,300 / **49,000** / 38,100. Points/s: normal ~400-530 (owner ~400), big ~640-700 (owner ~800), King chain ~1,000+.
What decides 50k now: the number of Kings per round (2-3 typical; it depends on gold spawns).

### Round 3 of live tuning (v1.5.0) - averages above 50k

Biggest discoveries (probes in `tools/`):
- **The hammer is moved by raw mouse MOVEMENT, not mouse position** (`tools/reach_probe.py`, `tools/delta_probe.py`). Under the locked cursor, absolute moves only looked absolute because each started from the centre; that model drifted, shifted ~100 px between rounds, and could not reach the far rim. `aim.RelativeAim`: track the hammer, nudge by distance / gain (~0.66-0.69 px per mouse unit, ~53 ms latency), correct from every settled ring sighting, gains learned as lines in screen y (perspective). The game clamps the hammer at the rim; the whole floor is reachable.
- **Screen capture is vsync-locked at the monitor rate** (owner: 75 Hz; GDI/mss grab ~13.3 ms whatever the size). So: capture thread (`fastgrab.FastGrab`, half size) -> vision thread (lookup-table colours `vision.classify_fast`, every 4th full-res pixel: 99% the same Propaes, 7.5 ms) -> ~63 frames analysed/s (every frame Roblox draws). Score/end-of-round/disconnect run in a third thread from small full-size grabs.
- Installing `dxcam` was blocked by the session's safety rules; the GDI StretchBlt grabber needs no extra packages.
- Owner's mouse has "Enhance pointer precision" ON; probably the cause of the remaining ~18 px median aim error. Not changed (it's the owner's system setting).
- Owner confirmed: hitting a gold does NOT reset the King chain, but the King matters more, so the lock stays King-only. The big hammer hits only inside the green ring. The "skip the first King" wiki trick did not produce extra Kings (tested twice).

Priorities (owner's request): King > gold (6000) > light blue (900) > lavender (300) > brown (100); fresh Propaes (< 0.65 s) first, older ones (< 1.2 s) only when nothing fresher is up. Big hammer = sweep the whole board (`Brain._sweep`).

Last batch (3 rounds): 47,600 / 48,750 / **57,800** (best). Before that: 46,150 / 48,250 / 49,300 and 47,450 / **51,050**. Normal-play clicks land ~82%, King clicks 92-100%, ~1 -200 per round.
