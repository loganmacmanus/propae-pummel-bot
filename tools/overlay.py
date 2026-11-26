"""Draw what the vision sees on frames of a recording (dev tool, needs opencv).
python -m tools.overlay <video> <out_dir> frame [frame ...] [--scale=0.6]"""
import os
import sys
import time

import cv2

from propae_bot import vision

COL = {"brown": (40, 120, 220), "lavender": (200, 120, 230), "gold": (0, 230, 255),
       "lightblue": (255, 220, 120), "indigo": (0, 0, 255), "king": (0, 255, 0)}


def main(argv):
    scale = 1.0
    args = []
    for a in argv:
        if a.startswith("--scale="):
            scale = float(a.split("=")[1])
        else:
            args.append(a)
    video, out = args[0], args[1]
    os.makedirs(out, exist_ok=True)
    cap = cv2.VideoCapture(video)
    for fr in map(int, args[2:]):
        cap.set(cv2.CAP_PROP_POS_FRAMES, fr)
        ok, f = cap.read()
        if not ok:
            continue
        if scale != 1.0:
            f = cv2.resize(f, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        t = time.perf_counter()
        b = vision.find_board(f)
        t1 = time.perf_counter()
        ps = vision.find_propaes(f, b) if b else []
        ring = vision.find_ring(f, b) if b else None
        t2 = time.perf_counter()
        pa = vision.find_play_again(f)
        print(f"{fr}: board={b and (round(b.cx), round(b.cy), round(b.ax), round(b.ay))} "
              f"n={len(ps)} ring={ring and (round(ring.x), round(ring.y), round(ring.rx))} "
              f"playagain={pa} board {1000*(t1-t):.1f}ms propaes {1000*(t2-t1):.1f}ms")
        if b:
            cv2.ellipse(f, (int(b.cx), int(b.cy)), (int(b.ax), int(b.ay)), 0, 0, 360,
                        (255, 255, 255), 1)
        for p in ps:
            c = COL[p.kind]
            cv2.rectangle(f, (int(p.left), int(p.top)), (int(p.right), int(p.bottom)), c, 2)
            cv2.circle(f, (int(p.x), int(p.y)), 5, c, -1)
            cv2.putText(f, f"{p.kind} {p.value}", (int(p.left), int(p.top) - 4),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, c, 1)
        if ring:
            cv2.ellipse(f, (int(ring.x), int(ring.y)), (int(ring.rx), int(ring.ry)), 0, 0, 360,
                        (255, 0, 255), 2)
        if b:
            x, y, w, h = b.bbox
            f = f[max(0, int(y - 0.25 * h)):y + h + 10, max(0, x - 10):x + w + 10]
        cv2.imwrite(os.path.join(out, f"ov{fr}.jpg"), f)


if __name__ == "__main__":
    main(sys.argv[1:])
