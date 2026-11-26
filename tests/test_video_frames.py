"""Vision checks against the owner's recording (not in the repo: it shows usernames).
Run: python -m tests.test_video_frames <video>"""
import sys

import cv2

from propae_bot import vision

# frame -> (score on the display, kinds that must be seen)
CASES = {
    450: (1350, set()),
    2200: (16200, {"brown", "gold", "indigo"}),  # its lightblue is mid-hit under a POW!
    4000: (32100, {"brown", "lavender", "indigo", "lightblue"}),
    4560: (37050, {"brown", "indigo", "gold"}),
    4620: (37050, set()),
}


def _shape(f, scale):
    if scale == "live":
        return cv2.resize(f, (f.shape[1], 1017), interpolation=cv2.INTER_AREA)
    if scale != 1.0:
        return cv2.resize(f, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return f


def main(path):
    cap = cv2.VideoCapture(path)
    bad = 0
    # 1.0 / 0.6 = as recorded; 'live' = un-stretched to the 1017-high game area the bot sees
    for scale in (1.0, 0.6, 'live'):
        for fr, (score, kinds) in CASES.items():
            cap.set(cv2.CAP_PROP_POS_FRAMES, fr)
            f = cap.read()[1]
            f = _shape(f, scale)
            b = vision.find_board(f)
            ps = vision.find_propaes(f, b) if b else []
            got = {p.kind for p in ps}
            sc = vision.read_score(f, b) if b else None
            # at 60% size mid-round score reads may fail; the end-of-round read must work
            need_score = scale == 1.0 or fr >= 4560
            ok = b is not None and kinds <= got and (sc == score or not need_score)
            bad += not ok
            print(f"{'ok ' if ok else 'BAD'} scale={scale} frame={fr} score={sc} "
                  f"(want {score}) kinds={sorted(got)}")
        cap.set(cv2.CAP_PROP_POS_FRAMES, 4640)
        f = _shape(cap.read()[1], scale)
        pa = vision.find_play_again(f)
        print(f"{'ok ' if pa else 'BAD'} scale={scale} play again at {pa}")
        bad += pa is None
        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        f = _shape(cap.read()[1], scale)
        nb = vision.find_board(f)
        print(f"{'ok ' if nb is None else 'BAD'} scale={scale} arcade view -> no board")
        bad += nb is not None
    print("FAILED" if bad else "all passed")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main(sys.argv[1])
