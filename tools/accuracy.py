"""How many clicks land? Joins each click in a live swing log with what happened to its
target. A click "lands" when its target goes down within 0.45 s of it.
python -m tools.accuracy <swings.jsonl> [...]"""
import collections
import json
import math
import sys


def report(path):
    rows = [json.loads(line) for line in open(path, encoding="utf-8")]
    targets = {e["tid"]: e for e in rows if e.get("event") == "target" and "tid" in e}
    clicks = [e for e in rows if "event" not in e and e.get("clicked") and e.get("tid")]
    clicks = [c for c in clicks if not c.get("big") and c.get("kind") != "king"]
    out = collections.defaultdict(lambda: [0, 0])
    offs_hit, offs_miss = [], []
    for c in clicks:
        t = targets.get(c["tid"])
        if t is None:
            continue
        # time from this click to the target disappearing
        gone = t["gone_after_last_swing"] if t["swings"] == 1 else None
        if gone is None:  # several swings at it: only the last can be judged exactly
            continue
        landed = 0 <= gone < 0.45
        why = "landed" if landed else ("gone before the slam" if gone < 0 else "still up after")
        for key in ("all", "quick" if c.get("quick") else "checked", c["kind"], why):
            out[key][0] += landed
            out[key][1] += 1
        if c.get("reads") and c.get("rx"):
            dx, dy = c["reads"][-1][1], c["reads"][-1][2]
            d = math.hypot(dx / c["rx"], dy / (0.66 * c["rx"]))
            (offs_hit if landed else offs_miss).append(round(d, 2))
    print(path.split("/")[-1].split("\\")[-1])
    for k, (h, n) in sorted(out.items(), key=lambda kv: -kv[1][1]):
        print(f"   {k:22s} {h:4d}/{n:<4d} = {100 * h / max(1, n):3.0f}%")
    if offs_hit or offs_miss:
        med = lambda v: sorted(v)[len(v) // 2] if v else None  # noqa: E731
        print(f"   ring offset (radii) when landed: median {med(offs_hit)}  when missed: "
              f"median {med(offs_miss)}  (n={len(offs_hit)}/{len(offs_miss)})")


if __name__ == "__main__":
    for p in sys.argv[1:]:
        report(p)
