"""Spill with fake detections, the spill model answering every 5th frame. Run: python3 -m tests.test_spill"""
from node.plugins.base import Frame, Obj
from node.plugins.spill import SpillPlugin

PERSON = Obj(7, 0, 0.9, (0.58, 0.30, 0.68, 0.75), source=1)
SPILLS = {  # name: (box, confidence, seen from, seen until)
    "A real spill":            ((0.30, 0.60, 0.40, 0.70), 0.60, 1.0, 20.0),
    "B under a person":        ((0.60, 0.60, 0.65, 0.70), 0.70, 1.0, 20.0),
    "C too small (92 px)":     ((0.10, 0.80, 0.11, 0.81), 0.70, 1.0, 20.0),
    "D outside the zone":      ((0.50, 0.10, 0.60, 0.20), 0.70, 1.0, 20.0),
    "E one-frame blip":        ((0.80, 0.80, 0.90, 0.90), 0.70, 10.0, 10.0),
    "F low confidence":        ((0.15, 0.55, 0.25, 0.65), 0.30, 1.0, 20.0),
}


def run():
    plugin = SpillPlugin("test-cam", {"zones": [[[0, 0.5], [1, 0.5], [1, 1], [0, 1]]], "min_confidence": 0.45})
    got = []
    for n in range(0, 300):  # 60 s at 5 fps
        t = n / 5
        objs = [PERSON]
        if n % 5 == 0:  # the spill model runs every 5th frame
            objs += [Obj(-1, 1, conf, box, source=5) for box, conf, a, b in SPILLS.values() if a <= t <= b]
        for ev in plugin.on_frame(Frame("test-cam", n, t, objs)):
            got.append((ev["class"], ev["track_id"], round(t, 1), ev["severity"]))
            print(f"t={t:5.1f}s  {ev['class']:15s} track {ev['track_id']}  {ev['severity']:8s} {ev['extra']}")
    assert got == [("spill_detected", 1, 3.0, "warning"), ("spill_end", 1, 50.0, "info")], f"unexpected: {got}"
    print("ok  only the real spill alerts, after 3 checks over 2 s; person-covered, small, out-of-zone,")
    print("    blip and low-confidence spills never alert; spill_end 30 s after it was last seen")
    test_scattered_sightings()
    test_person_missed_once()
    test_limit_and_stats()
    print("PASS: real spills alert; scattered blips, people the detector misses once and the usual filters do not; "
          "spills held are limited; counts say why spills were skipped")


BOX = (0.30, 0.60, 0.40, 0.70)


def play(plugin, seconds, objs):
    """5 frames per second, the spill model answering every 5th frame; objs(n, t) gives the objects of frame n."""
    out = []
    for n in range(int(seconds * 5)):
        out += plugin.on_frame(Frame("c", n, n / 5, objs(n, n / 5)))
    return out


def spill(box=BOX, conf=0.7):
    return Obj(-1, 1, conf, box, source=5)


def test_scattered_sightings():
    # the live pattern: "spill" on about 1 check in 15 (3 sightings in 45 s); a real spill is seen on nearly every check
    got = play(SpillPlugin("c", {}), 120, lambda n, t: [spill()] if n % 75 == 0 else [])
    assert got == [], f"blips 15 s apart are not a spill: {got}"
    got = play(SpillPlugin("c", {}), 10, lambda n, t: [spill()] if n % 10 == 0 else [])  # one check missed each time
    assert [e["class"] for e in got] == ["spill_detected"], "a real spill missed on every other check still alerts"
    print("ok  sightings 15 s apart never confirm; a spill seen every 2 s (one check missed) still alerts")


def test_person_missed_once():
    # the model calls a standing person a spill; the person detector misses them on some spill checks
    person = Obj(7, 0, 0.9, (0.29, 0.30, 0.41, 0.72), source=1)
    got = play(SpillPlugin("c", {}), 30, lambda n, t: ([spill((0.30, 0.40, 0.40, 0.70))] if n % 5 == 0 else [])
               + ([] if n % 10 == 0 else [person]))  # missed on every other spill check
    assert got == [], f"a person missed on the spill frame, but seen a moment before, is not a spill: {got}"
    print("ok  a person the detector misses on the spill frame is still not a spill (remembered for 1 s)")


def test_limit_and_stats():
    p = SpillPlugin("c", {"max_tracks": 2, "zones": [[[0, 0.5], [1, 0.5], [1, 1], [0, 1]]]})
    boxes = [(0.05 + 0.2 * i, 0.6, 0.15 + 0.2 * i, 0.7) for i in range(4)] + [(0.3, 0.1, 0.4, 0.2)]  # last: outside
    play(p, 10, lambda n, t: [spill(b) for b in boxes] + [spill(BOX, 0.2)] if n % 5 == 0 else [])
    s = p.stats()
    assert s["tracks"] == 2 and s["refused"] > 0 and s["alerts"] == 2, s
    assert s["outside_zone"] == 10 and s["low_confidence"] == 10 and s["detections"] == 60, s
    assert p.stats()["detections"] == 0, "counts are since the last call"
    print("ok  at most max_tracks held (the rest counted as refused); counts: detections, skipped and why, alerts")


if __name__ == "__main__":
    run()
