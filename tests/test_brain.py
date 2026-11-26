"""Target choice rules. Run: python -m tests.test_brain"""
import math
import random

from propae_bot.brain import Brain
from propae_bot.tracker import Track
from propae_bot.vision import Board

B = Board(500, 400, 480, 320)
RX, RY = 48, 32


def T(i, x, y, kind, first=0.8):
    t = Track(i, x, y, first, first, 900, y - 40, y + 15, x - 20, x + 20)
    t.votes[kind] += 1
    return t


def test_never_near_indigo(n=3000):
    rng = random.Random(1)
    br = Brain(B)
    chosen = 0
    for _ in range(n):
        tracks = []
        for i in range(rng.randint(1, 10)):
            kind = rng.choice(["brown", "brown", "lavender", "gold", "lightblue", "indigo",
                               "indigo", "king"])
            a = rng.uniform(0, 2 * math.pi)
            r = rng.uniform(0, 0.9)
            tracks.append(T(i, B.cx + r * B.ax * math.cos(a), B.cy + r * B.ay * math.sin(a), kind))
        aim = br.choose(tracks, 1.0, (B.cx, B.cy), RX, RY)
        if aim is None:
            continue
        chosen += 1
        for t in tracks:
            if t.kind == "indigo":
                d = math.hypot((aim.x - t.x) / RX, (aim.y - t.y) / RY)
                assert d >= br.p.safety, (d, aim, t)
    assert chosen > n * 0.5, chosen


def test_prefers_value_and_king():
    br = Brain(B)
    tracks = [T(1, 300, 400, "brown"), T(2, 700, 400, "lightblue")]
    assert br.choose(tracks, 1.0, (500, 400), RX, RY).main == 2
    kx, ky = br.king_spot()
    tracks.append(T(3, kx, ky, "king"))
    assert br.choose(tracks, 1.0, (500, 400), RX, RY).main == 3
    # a "King" far from the King's spot is a misread and gets no special treatment
    far = T(5, 150, 600, "king")
    assert Brain(B).choose([far, T(6, 700, 400, "lightblue")], 1.0, (500, 400), RX, RY).main == 6


def test_skips_old_propaes():
    br = Brain(B)
    old, fresh = T(1, 300, 400, "lightblue", first=0.0), T(2, 700, 400, "brown", first=1.0)
    assert br.choose([old, fresh], 1.3, (500, 400), RX, RY).main == 2  # 1.3 s old: skip
    assert br.choose([old], 1.3, (500, 400), RX, RY) is None


def test_big_hammer_sweeps_board():
    br = Brain(B)
    br.big = True
    spots = set()
    for i in range(12):  # nothing up: it still keeps slamming, moving across the board
        aim = br.choose([T(9, 500, 400, "indigo")], 1.0, (500, 400), 3 * RX, 3 * RY)
        assert aim is not None
        spots.add((round(aim.x), round(aim.y)))
    assert len(spots) >= 4, spots
    # a gold anywhere wins the next slam
    aim = br.choose([T(1, 300, 300, "brown"), T(2, 760, 520, "gold")], 1.0, (500, 400),
                    3 * RX, 3 * RY)
    assert 2 in aim.targets


def test_only_indigo():
    br = Brain(B)
    assert br.choose([T(1, 500, 400, "indigo")], 1.0, (500, 400), RX, RY) is None


def test_no_double_swing():
    br = Brain(B)
    t = T(1, 500, 400, "brown", first=1.1)
    t.swings, t.swung_at = 1, 0.9
    assert br.choose([t], 1.0, (500, 400), RX, RY) is None      # just swung
    assert br.choose([t], 1.6, (500, 400), RX, RY) is not None  # still up: retry



def test_keeps_hitting_king():
    br = Brain(B)
    kx, ky = br.king_spot()
    k = T(1, kx, ky, "king")
    gold = T(2, 300, 400, "gold", first=0.9)
    now = 1.0
    for i in range(6):  # back-to-back hits; nothing else in between, even a gold
        aim = br.choose([k, gold], now, (500, 400), RX, RY)
        assert aim is not None and (aim.x, aim.y) == (kx, ky), (i, aim)
        br.note_swing(aim.x, aim.y, now)
        assert br.choose([k, gold], now + 0.02, (500, 400), RX, RY) is None  # waits
        now += br.p.king_retry + 0.01
    # the hammer hides the King for a moment: still locked on its spot
    aim = br.choose([gold], now, (500, 400), RX, RY)
    assert aim is not None and (aim.x, aim.y) == (kx, ky)
    br.note_swing(aim.x, aim.y, now)
    # gone for a while: back to normal targets (a fresh gold)
    later = now + br.p.king_grace + 0.2
    gold = T(2, 300, 400, "gold", first=later - 0.3)
    aim = br.choose([gold], later, (500, 400), RX, RY)
    assert aim is not None and aim.main == 2


def test_big_hammer_ignores_indigo_and_groups():
    br = Brain(B)
    tracks = [T(1, 480, 400, "brown"), T(2, 540, 410, "brown"), T(3, 510, 440, "lavender"),
              T(4, 600, 400, "indigo")]
    assert br.choose(tracks, 1.0, (500, 400), RX, RY) is None or \
        br.choose(tracks, 1.0, (500, 400), RX, RY).main != 4
    br.big = True
    aim = br.choose(tracks, 1.0, (500, 400), 3 * RX, 3 * RY)
    assert aim is not None and len(aim.targets) >= 3, aim


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
