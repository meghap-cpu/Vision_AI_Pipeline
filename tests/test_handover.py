"""Tracker ID switches: a person who comes back with a new track ID where they were lost a moment ago keeps their
incident (ppe, man_down, worker_at_height); two real people side by side stay apart. Run: python3 -m tests.test_handover"""
from node.plugins.base import Frame, Handover, Obj
from node.plugins.man_down import ManDownPlugin
from node.plugins.ppe import PPEPlugin
from node.plugins.worker_at_height import WorkerAtHeightPlugin
from tests import test_man_down as md, test_ppe as pp, test_worker_at_height as wah

A = (0.10, 0.20, 0.20, 0.80)


def box(tid, b):
    return Obj(tid, 0, 0.9, b, source=1)


def test_helper():
    def lost_at(seen):
        return {1: {"box": A, "seen": seen}}
    moved_a_bit = (0.11, 0.21, 0.21, 0.81)
    st = lost_at(0.0)
    assert Handover(3.0)(st, [box(2, moved_a_bit)], 1.0, "seen") == {2: 1} and list(st) == [2], st
    assert Handover(3.0)(lost_at(0.0), [box(2, A)], 4.0, "seen") == {}, "lost too long ago: a new person"
    assert Handover(3.0)(lost_at(0.0), [box(2, (0.21, 0.20, 0.31, 0.80))], 1.0, "seen") == {}, "beside it: someone else"
    assert Handover(3.0)(lost_at(0.0), [box(1, A), box(2, A)], 1.0, "seen") == {}, "still seen: not lost"
    B = (0.50, 0.20, 0.60, 0.80)
    st = {1: {"box": A, "seen": 0.0}, 3: {"box": B, "seen": 0.0}}
    assert Handover(3.0)(st, [box(7, B), box(8, A), box(9, A)], 1.0, "seen") == {7: 3, 8: 1}, \
        "two lost, three new: each lost person claimed once, by the best overlap"
    # as recorded on the test clip (ids 13 -> 19): the new ID shows up one frame before the old one is dropped
    h, st = Handover(3.0), {}
    for ts, objs in ((13.2, [box(13, A)]), (13.4, [box(13, A), box(19, moved_a_bit)]), (13.6, [box(19, moved_a_bit)])):
        moved = h(st, objs, ts, "seen", busy=lambda s: s["raised"])
        for o in objs:
            st.setdefault(o.track_id, {"raised": o.track_id == 13}).update(box=o.box, seen=ts)
    assert moved == {19: 13} and st[19]["raised"], "a 0.2 s old ID takes over when the old one drops"
    st = {13: {"box": A, "seen": 13.4, "raised": True}, 19: {"box": A, "seen": 13.6, "raised": True}}
    assert Handover(3.0)(st, [box(19, A)], 13.6, "seen", busy=lambda s: s["raised"]) == {}, "busy: never replaced"
    print("ok  helper: a new ID overlapping where someone was lost under handover_s ago takes over, also when it "
          "appeared a frame before the old one dropped; too late, beside it, still seen, or busy -> no; "
          "each lost person claimed once")


def test_height():
    p = WorkerAtHeightPlugin("c", wah.ZONE)
    p.client = wah.CountingVLM(wah.NO_VEST)
    beside = (0.21, 0.20, 0.31, 0.80)  # a second worker right next to the first, arriving as the ID switches
    got = []
    for n in range(110):  # 5 fps
        t = n / 5
        objs = [box(1, A)] if t < 8 else [box(2, A), box(5, beside)] if t < 16 else []
        got += p.on_frame(Frame("c", n, t, objs, pixels=wah.IMG))
    by = {}
    for e in got:
        by.setdefault(e["incident"], []).append((e["class"], e["track_id"]))
    assert sorted(by.values()) == [[("at_height_violation", 1), ("at_height_left", 2)],
                                   [("at_height_violation", 5), ("at_height_left", 5)]], by
    assert p.stats()["handovers"] == 1
    p = WorkerAtHeightPlugin("c", {"zones": [[[0.0, 0.0], [1.0, 0.0], [1.0, 0.6], [0.0, 0.6]]]})  # height: upper part
    p.client = wah.CountingVLM(wah.NO_VEST)
    up, down = (0.10, 0.20, 0.20, 0.55), (0.10, 0.30, 0.20, 0.65)  # feet inside, then just below the zone
    got = []
    for n in range(40):
        t = n / 5
        objs = [box(1, up)] if t < 3 else [box(1, down), box(4, up)]  # 1 steps down, 4 climbs to their spot
        got += p.on_frame(Frame("c", n, t, objs, pixels=wah.IMG))
    assert {e["track_id"] for e in got if e["class"] == "at_height_violation"} == {1, 4}, got
    assert p.stats()["handovers"] == 0, "stepped down but still in view: not lost, so not taken over"
    print("ok  height: ID 1 -> 2 in the same place is one incident (no second alert, nothing left open for review); "
          "the worker beside them is their own")


def test_man_down():
    p = ManDownPlugin("c", {})
    got = md.run_plugin(p, 10, lambda t: [md.person(1, md.UPRIGHT, lying=True)])
    got += md.run_plugin(p, 5, lambda t: [], start=10)  # someone kneels in front: hidden for 5 s
    got += md.run_plugin(p, 20, lambda t: [md.person(2, md.UPRIGHT, lying=True)], start=15)  # back with a new ID
    got += md.run_plugin(p, 6, lambda t: [md.person(2, md.UPRIGHT)], start=35)  # helped up
    assert [(e["class"], e["extra"].get("why")) for e in got] == [("man_down", None), ("man_down_end", "recovered")], got
    assert got[0]["incident"] == got[1]["incident"], "one incident"
    print("ok  man down: hidden for 5 s, back with a new ID -> the same alarm carries on and ends as recovered")
    p = ManDownPlugin("c", {})                 # an alarmed person hidden longer than handover_s (10 s), under lost_s
    got = md.run_plugin(p, 10, lambda t: [md.person(1, md.UPRIGHT, lying=True)])
    got += md.run_plugin(p, 30, lambda t: [], start=10)  # a vehicle parks in front for 30 s
    got += md.run_plugin(p, 20, lambda t: [md.person(2, md.UPRIGHT, lying=True)], start=40)  # still there, new ID
    assert [e["class"] for e in got] == ["man_down"], f"one alarm, not a second one for the same person: {got}"
    p = ManDownPlugin("c", {})                 # someone NOT alarmed yet keeps the short window
    md.run_plugin(p, 3, lambda t: [md.person(1, md.UPRIGHT, lying=True)])
    md.run_plugin(p, 30, lambda t: [], start=3)
    md.run_plugin(p, 1, lambda t: [md.person(2, md.UPRIGHT, lying=True)], start=33)
    assert 2 in p.people and p.people[2]["down"] is None, "fresh after 30 s: not taken over (would carry down from t=1)"
    print("ok  man down: an alarmed person hidden 30 s (under lost_s) is still the same alarm; others keep handover_s")


def test_ppe():
    p = PPEPlugin("c", {"duration_s": 10, "stability_frames": [8, 10]})
    got = pp.play(p, 14, lambda n: [box(2, pp.PEOPLE[2]), pp.head(2, pp.NO_HARDHAT)])
    got += pp.play(p, 6, lambda n: [box(9, pp.PEOPLE[2]), pp.head(2, pp.HARDHAT)], start=14)  # new ID, hardhat on
    assert [(e["class"], e["extra"].get("why")) for e in got] == [("no_hardhat", None), ("no_hardhat_end", "wearing")], got
    assert got[0]["incident"] == got[1]["incident"]
    print("ok  ppe: new ID mid-incident keeps the checks and the incident; it closes as wearing, not left open")


if __name__ == "__main__":
    test_helper()
    test_height()
    test_man_down()
    test_ppe()
    print("PASS: a tracker ID switch no longer splits an incident; people side by side stay apart")
