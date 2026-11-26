"""Summarise one live round's swing log: King runs (first King swing -> big hammer),
big-hammer time, swings per second, swings per kind.
python -m tools.round_stats <swings.jsonl> [more.jsonl ...]"""
import collections
import json
import sys


def stats(path):
    allrows = [json.loads(line) for line in open(path, encoding="utf-8")]
    golds = [e for e in allrows if e.get("event") == "gold"]
    sc = [e for e in allrows if e.get("event") == "score"]
    # points per second by phase, from consecutive score reads that look sane
    phase = collections.defaultdict(lambda: [0.0, 0.0])
    for a, b in zip(sc, sc[1:]):
        dt, ds = b["t"] - a["t"], b["score"] - a["score"]
        if 0 < dt < 2.5 and -1000 <= ds <= 15000:
            k = "big" if a["big"] else "king" if a["king"] else "normal"
            phase[k][0] += ds
            phase[k][1] += dt
    L = [e for e in allrows if "event" not in e]
    if not L:
        return None
    t0 = L[0]["t"]
    kinds = collections.Counter(e.get("kind") for e in L)
    big = [e["t"] - t0 for e in L if e.get("big")]
    periods = []
    for t in big:
        if periods and t - periods[-1][1] < 1.5:
            periods[-1][1] = t
        else:
            periods.append([t, t])
    kt = [e["t"] - t0 for e in L if e.get("kind") == "king"]
    runs = []
    for t in kt:
        if runs and t - runs[-1][1] < 1.5:
            runs[-1][1] = t
            runs[-1][2] += 1
        else:
            runs.append([t, t, 1])
    # King run length = first King swing -> start of the next big hammer (if one came)
    lengths = []
    for a, b, n in runs:
        nxt = [p[0] for p in periods if p[0] >= a - 0.5]
        if nxt and nxt[0] - b < 2.0:
            lengths.append((round(nxt[0] - a, 2), n, "big"))
        else:
            lengths.append((round(b - a, 2), n, "NO big"))
    span = L[-1]["t"] - t0
    return {
        "swings": len(L), "per_s": round(len(L) / max(1, span), 2),
        "kinds": dict(kinds),
        "king_runs (s, swings, result)": lengths,
        "big_seconds": round(sum(b - a for a, b in periods), 1),
        "points_per_s": {k: round(v[0] / v[1]) for k, v in phase.items() if v[1]},
        "seconds": {k: round(v[1], 1) for k, v in phase.items()},
        "golds": {"seen": len(golds), "swung": sum(g["swings"] > 0 for g in golds),
                  "missed_during_king": sum(g["swings"] == 0 and g["king"] for g in golds),
                  "missed_during_big": sum(g["swings"] == 0 and g["big"] for g in golds),
                  "missed_life_s": sorted(g["life"] for g in golds if g["swings"] == 0)},
    }


if __name__ == "__main__":
    for p in sys.argv[1:]:
        print(p.split("/")[-1].split("\\")[-1], stats(p))
