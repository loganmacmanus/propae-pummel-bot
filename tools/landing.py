"""Which clicks landed? Uses the SCORE display (read ~10x a second during a round):
a click landed if the score went up between its slam (~0.13 s after the click) and the
next click's slam. Score drops mean a -200 was hit.
python -m tools.landing <swings.jsonl> [...]"""
import bisect
import json
import sys


def report(path):
    rows = [json.loads(line) for line in open(path, encoding="utf-8")]
    clicks = sorted(e["pt"] for e in rows if e.get("event") == "click")
    reads = sorted((e["pt"], e["score"], e["big"], e["king"]) for e in rows
                   if e.get("event") == "score" and "pt" in e)
    if not clicks or len(reads) < 10:
        print(path, "no data")
        return
    # drop one-off misreads: keep reads that agree with a neighbour
    clean = [r for i, r in enumerate(reads)
             if any(abs(reads[j][1] - r[1]) <= 3000 for j in (i - 1, i + 1) if 0 <= j < len(reads))]
    times = [r[0] for r in clean]
    res = {"normal": [0, 0, 0], "big": [0, 0, 0], "king": [0, 0, 0]}
    swings = {round(e["pt"], 3): e for e in rows if "event" not in e and e.get("pt")}
    split = {}
    for i, c in enumerate(clicks):
        a = c + 0.10
        b = (clicks[i + 1] if i + 1 < len(clicks) else c + 0.25) + 0.15
        ia = bisect.bisect_right(times, a) - 1
        ib = bisect.bisect_left(times, b)
        if ia < 0 or ib >= len(clean) or clean[ib][0] - clean[ia][0] > 0.6:
            continue  # no clean reads around this click
        d = clean[ib][1] - clean[ia][1]
        ph = "big" if clean[ia][2] else "king" if clean[ia][3] else "normal"
        res[ph][0] += d > 0
        res[ph][1] += 1
        res[ph][2] += d < 0
        sw = swings.get(round(c, 3))
        if sw and ph == "normal":
            age = sw.get("age")
            keys = [f"kind={sw.get('kind')}", "quick" if sw.get("quick") else "checked",
                    f"age {'<0.3' if age is not None and age < 0.3 else '0.3-0.7' if age is not None and age < 0.7 else '0.7-1.1' if age is not None and age < 1.1 else '>1.1'}"]
            if sw.get("reads"):
                rx = sw.get("rx") or 48
                dx, dy = sw["reads"][-1][1], sw["reads"][-1][2]
                off = (dx * dx / rx / rx + dy * dy / (0.66 * rx) ** 2) ** 0.5
                keys.append("ring off <0.3" if off < 0.3 else "ring off 0.3-0.6" if off < 0.6 else "ring off >0.6")
            for k in keys:
                v = split.setdefault(k, [0, 0])
                v[0] += d > 0
                v[1] += 1
    name = path.split("/")[-1].split("\\")[-1]
    for k, (ok, n) in sorted(split.items()):
        print(f"{name}   normal-mode split {k:18s} {ok}/{n} = {100 * ok / max(1, n):.0f}%")
    for ph, (ok, n, neg) in res.items():
        if n:
            print(f"{name} {ph:6s}: {ok}/{n} clicks landed = {100 * ok / n:.0f}%   "
                  f"(score went down: {neg})")


if __name__ == "__main__":
    for p in sys.argv[1:]:
        report(p)
