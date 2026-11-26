"""Track Propaes through a recording and report spawn rates and how long each stays up.
python -m tools.analyze <video> [first_frame] [last_frame] [every]"""
import collections
import json
import sys

import cv2

from propae_bot import vision
from propae_bot.tracker import Tracker


def main(video, first=96, last=4600, every=2):
    cap = cv2.VideoCapture(video)
    fps = cap.get(cv2.CAP_PROP_FPS)
    cap.set(cv2.CAP_PROP_POS_FRAMES, first)
    board = None
    tr = None
    rows = []
    i = first
    while i <= last:
        ok, f = cap.read()
        if not ok:
            break
        if (i - first) % every == 0:
            if board is None:
                board = vision.find_board(f)
                if board:
                    tr = Tracker(board)
            if board is not None:
                ps = vision.find_propaes(f, board)
                tr.update(ps, i / fps)
                rows.append(len(ps))
        i += 1
    tr.update([], (last + 60) / fps)
    tr.update([], (last + 120) / fps)
    life = collections.defaultdict(list)
    for t in tr.finished:
        if t.seen >= 3:
            life[t.kind].append(t.last - t.first)
    print(f"frames analysed: {len(rows)}, mean on screen: {sum(rows)/max(1,len(rows)):.1f}, "
          f"max: {max(rows)}")
    for k, v in sorted(life.items()):
        v.sort()
        print(f"{k:10s} n={len(v):4d}  life s: p10={v[len(v)//10]:.2f} "
              f"median={v[len(v)//2]:.2f} p90={v[9*len(v)//10]:.2f} max={v[-1]:.2f}")
    json.dump({k: v for k, v in life.items()}, open("analysis.json", "w"))


if __name__ == "__main__":
    a = sys.argv
    main(a[1], *(int(x) for x in a[2:]))
