## ⚠️ WARNING: FOR TESTING AND EDUCATIONAL PURPOSES ONLY

**Using this bot breaks Roblox's Terms of Use. Your Roblox account can be permanently banned.** This repository is shared to show the computer-vision and automation techniques. It is not an invitation to use it on a live account. You use it entirely at your own risk; the author accepts no responsibility for bans, lost progress or anything else.

---

<p align="center"><img src="assets/icon.png" width="96" alt="Propae Pummel Bot icon"></p>

<h1 align="center">Propae Pummel Bot</h1>

<p align="center">A Windows app that plays <b>Propae Pummel</b>, the whack-a-mole game in the Atlanthian Arcade of the Roblox game <b>Loomian Legacy</b>.<br>Pick a goal, press Start, and it plays for you.</p>

---

## What it does

Propae Pummel is a 75-second round. Propaes pop out of a round floor and you hit them with a hammer that follows your mouse. Each round costs 250 Loomicoins and pays 1 Tix per 1,000 points.

| Propae | Points | What the bot does |
|---|---|---|
| Brown, orange beak | +100 | Hits it |
| Lavender | +250 | Hits it |
| Gold | +500 | Top priority after the King: every 4th gold hit summons the King |
| Light blue | +750 | Next after gold, then lavender, then brown |
| **Indigo (dark blue)** | **−200** | **Never hits it**, and keeps the hammer well away from it |
| King (crowned, in the middle) | +200 → +1,000, then the big hammer | Appears after 4 gold hits. The bot locks onto it and hits it back to back (hitting anything else resets its chain) until the hammer turns huge for ~10 s, then sweeps up whole groups per swing. No −200 Propaes appear during the big hammer |

| Goal | What happens |
|---|---|
| **1 / 5 / 10** | Plays that many rounds |
| **Saddle (50k)** | Plays until a round scores 50,000+ (unlocks the **Propae Saddle K** in the Tix shop), up to 25 rounds |

It starts rounds for you: it presses **F** at the machine, and clicks **Play Again** between rounds (you can turn that off). The app shows a **top-down map** of the arena: every Propae with its value, red no-go zones around the −200s, the hammer ring, and a dashed line to the next target. It reads the score off the machine at the end of every round and keeps your best score and total Tix in **Your record**.

## Download and install

1. Open this repo's **[Releases](../../releases)** page and download **`PropaeBot.exe`**. You don't need Python.
2. Windows may show *"Windows protected your PC"* because the app isn't code-signed. Click **More info → Run anyway**.
3. Optional: right-click the exe → **Send to → Desktop (create shortcut)** for a desktop icon.

**Requirements:** Windows 10 or 11, with Roblox running **in a window** (not fullscreen).

## How to use

1. Open Roblox and walk to a Propae Pummel machine in the Atlanthian Arcade (Entertainment District, bottom floor).
2. Open **Propae Pummel Bot**, pick a goal, then press **Start** (or **F8**).
3. Press **F** at the machine to start a round. The bot takes over as soon as the board appears.
4. Keep the Roblox window focused and leave the mouse alone while it plays. Press **F8** at any time to stop instantly.

If Roblox disconnects (for example the 20-minute idle kick), the bot notices the dialog and stops.

Your settings and history are saved in `%APPDATA%\PropaeBot\`.

## How it works

- **Sees the screen.** It screenshots the Roblox window, finds the glowing cyan rim of the floor, and picks out each Propae by its body colour. It never reads or changes Roblox's memory.
- **Tells the effects apart.** Score pop-ups, *POW!* bursts, smoke and the hammer are bright or saturated; Propae bodies are muted. Blobs that look like *POW!* lettering are thrown out, and a "gold" blob that appears right where it just swung is ignored.
- **Measures the board's shape every time.** The window's shape changes how round the floor looks, so the bot measures it instead of assuming it.
- **Follows each Propae** from frame to frame, so it knows how long each one has been up and doesn't swing twice at one it already hit.
- **Moves the hammer like a hand does.** During a round the game locks the cursor and moves the hammer by how far the mouse *moves*, stopping it at the rim. The bot keeps track of where the hammer is, nudges the mouse by exactly the distance to the next target, and corrects itself every time it sees the ring standing still. It learns how far the hammer moves per nudge across the board (less at the far side, because of the camera angle).
- **Sees every frame.** One thread grabs the screen at half size on every refresh, a second analyses each frame as it arrives (about 60 a second, every frame Roblox draws) using a colour lookup table, and a third reads the score and watches for the end of the round. The hammer loop only swings, once every 0.2 s (as fast as the game allows), always using the newest picture.
- **Chooses the best swing.** It scores every possible swing by the points under the hammer divided by the time to get there, and gives a bonus to Propaes that have been up a while (they sink soon). Any swing whose hammer could reach an indigo Propae is rejected; if a good target stands next to one, it aims slightly to the far side. Right before every click it looks once more, in case an indigo just popped up under the hammer.
- **Plays like a human** (optional, on by default): curved, eased mouse flicks at varied speeds, small aim spread, varied click timing, now and then lets a +100 go, and short breaks between rounds with a longer one every few rounds.

Game facts the bot is built on, measured from a full recorded round:
- Most Propaes stay up about 1–1.6 seconds; about 5–6 are on the floor at a time.
- The hammer's green ring sits where the mouse points; after the King is hit, the ring gets about 2–3× bigger for a while.
- At 0:00 a blue **Play Again (₺250)** button appears above the red **Quit** button.

## Build from source

Needs Python 3.15 on Windows.

```powershell
python -m pip install -r requirements.txt
python main.py                                   # run the app
powershell -ExecutionPolicy Bypass -File .\build.ps1   # build dist\PropaeBot.exe + desktop shortcut
```

Dev checks:

```powershell
python -m tests.test_brain                       # swing choice never goes near an indigo
python -m tests.test_video_frames <recording>   # vision + score reading on a recording
python -m tests.dryrun_bot <recording>          # whole bot loop against a recording
python -m tools.overlay <recording> out 2200    # draw what the vision sees
python -m tools.analyze <recording>             # how long Propaes stay up
```

Recordings aren't in the repo because they show usernames and chat.

## Disclaimer

Automating gameplay is against Roblox's Terms of Use and could get your account banned. Use at your own risk.
