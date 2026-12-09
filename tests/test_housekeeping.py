"""Unattended object on made-up frames. Run: python3 -m tests.test_housekeeping

Story (5 fps): a striped car is in view during learning and drives off at 6 s (a ghost trap);
a still person stands far away all along; a bag appears at 5 s with its owner and a stopped car;
the owner leaves at 15 s; the bag is picked up at 40 s.
Expected: unattended_object (~35 s), object_removed (~45 s), and nothing for the ghost,
the still person or the stopped car."""
import numpy as np

from node.plugins.base import Frame, Obj
from node.plugins.housekeeping import HousekeepingPlugin

FPS, H, W = 5, 160, 320
STILL_PERSON = Obj(1, 0, 0.9, (0.11, 0.36, 0.20, 0.82))  # stands still all along, far from the bag
OWNER = Obj(2, 0, 0.9, (0.58, 0.60, 0.61, 0.75))          # stands right next to the bag
CAR = Obj(3, 2, 0.9, (0.76, 0.11, 0.98, 0.33))            # stops with the bag and stays (COCO class 2)


def image(rng, t, bag):
    img = np.clip(100 + rng.normal(0, 2, (H, W)), 0, 255).astype(np.uint8)
    img[60:130, 40:60] = 180                               # the still person's pixels
    if t < 6.0:                                            # striped car in view during learning, then gone
        img[130:158, 200:296] = np.where((np.arange(96) // 16) % 2, 40, 170)  # wide stripes survive the blur
    if bag:
        img[90:120, 150:180] = 200                         # the bag
        img[20:50, 250:310] = 60                           # the stopped car
    return img


def story():
    for n in range(250):
        t = n / FPS
        bag = 5.0 <= t < 40.0
        people = [STILL_PERSON] + ([OWNER] if 5.0 <= t < 15.0 else []) + ([CAR] if bag else [])
        yield n, t, bag, people


def run(params):
    rng = np.random.default_rng(0)
    plugin = HousekeepingPlugin("test-cam", params)
    got = []
    for n, t, bag, people in story():
        for ev in plugin.on_frame(Frame("test-cam", n, t, people, pixels=image(rng, t, bag))):
            got.append((round(t, 1), ev["class"]))
    return got


def main():
    on = run({})
    print("ghost check on: ", on)
    assert [c for _, c in on] == ["unattended_object", "object_removed"], f"unexpected events: {on}"
    off = run({"ghost_check": False})
    print("ghost check off:", off)
    assert len(off) > len(on), "the test should trigger a ghost alert when the check is off"
    print("ok  bag alerted once; no alert for the ghost, the still person or the stopped car "
          "(and the ghost does fire when the check is off)")
    test_still_worker_flicker()
    test_names_and_limit()
    test_stats()
    print("PASS: bag alerted, ghosts / still people / stopped cars ignored, a flickering still worker too; names "
          "unique, objects held are limited, counts reach the health report")


def plain(rng, shapes):
    """A flat noisy frame with bright still shapes at (y1, y2, x1, x2)."""
    img = np.clip(100 + rng.normal(0, 2, (H, W)), 0, 255).astype(np.uint8)
    for y1, y2, x1, x2 in shapes:
        img[y1:y2, x1:x2] = 200
    return img


def play(plugin, seconds, shapes, people=lambda n: []):
    rng, got = np.random.default_rng(0), []
    for n in range(int(seconds * FPS)):
        t = n / FPS
        got += plugin.on_frame(Frame("c", n, t, people(n), pixels=plain(rng, shapes(t))))
    return got


def test_still_worker_flicker():
    worker = lambda t: [(60, 130, 40, 60)] if t >= 5 else []  # walks in at 5 s and stands still
    for miss in (3, 2):  # the detector misses them every 3rd / every 2nd frame
        got = play(HousekeepingPlugin("c", {}), 60, worker, lambda n: [] if n % miss == 0 else [STILL_PERSON])
        assert got == [], f"a still worker missed every {miss} frames is not a left object: {got}"
    print("ok  a still worker the detector misses every 2nd or 3rd frame raises nothing")


def test_names_and_limit():
    bags = lambda t: [(90, 120, 150, 180), (20, 50, 250, 300)] if t >= 6 else []  # two bags, same frame
    got = play(HousekeepingPlugin("c", {}), 40, bags)
    assert len(got) == 2 and got[0]["incident"] != got[1]["incident"], [(e["class"], e["incident"]) for e in got]
    p = HousekeepingPlugin("c", {"max_objects": 1})
    got = play(p, 40, bags)
    assert len(got) == 1 and p.stats()["refused"] > 0, "only max_objects are held; the rest are counted as refused"
    print("ok  two bags first seen together get different names; max_objects limits what is held")


def test_stats():
    from node.worker import _plugin_stats
    p = HousekeepingPlugin("c", {})
    play(p, 10, lambda t: [(90, 120, 150, 180)] if t >= 6 else [])
    s = p.stats()
    assert s["frames"] == 50 and s["learning"] == 0 and s["candidates"] > 0, s
    assert p.stats()["frames"] == 0, "counts are since the last call"

    class Cam:
        def __init__(self, plugin): self.plugin = plugin

    class Broken:
        def stats(self): raise RuntimeError("bad")
    total = _plugin_stats([Cam(p), Cam(p), Cam(Broken()), Cam(type("NoStats", (), {"stats": lambda self: None})())])
    assert total["objects"] == 2 and total["stats_errors"] == 1, total
    from node.plugins import REGISTRY
    for name, cls in REGISTRY.items():  # no plugin may hide stats() behind an attribute of the same name
        try:
            plugin = cls("c", {"zones": [[[0, 0], [1, 0], [1, 1], [0, 1]]]})
        except Exception:
            continue  # needs other settings; its stats() is checked where it is tested
        assert callable(plugin.stats) and (plugin.stats() is None or isinstance(plugin.stats(), dict)), name
    print("ok  counts: frames, candidates, objects; reset after each report; summed over cameras; a failing "
          "stats() is counted, not fatal")


if __name__ == "__main__":
    main()
