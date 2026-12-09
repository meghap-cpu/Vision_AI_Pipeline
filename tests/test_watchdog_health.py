"""Camera watchdog (start-up grace, steady-video rule) and health report (one failing value). Run:
python3 -m tests.test_watchdog_health"""
from node.monitoring.health import HealthReporter
from node.monitoring.watchdog import CameraWatchdog, SlowCameras


class Box:
    def __init__(self): self.events = []
    def add(self, ev): self.events.append(ev)


def test_slow_start_is_not_offline():
    now = [0.0]; box = Box()
    w = CameraWatchdog(["cam00", "cam01"], box, offline_after_s=15, startup_grace_s=60, clock=lambda: now[0])
    while now[0] < 120:
        if now[0] >= 45: w.seen(0)          # cam00 connects late (45 s), like the 16th camera of a busy jetson
        w.check(); now[0] += 0.5            # cam01 never connects
    got = [(e["camera_id"], e["class"]) for e in box.events]
    assert got == [("cam01", "camera_offline")], got
    assert box.events[0]["ts"] >= 60, "a never-seen camera is reported once the grace period is over"
    print("ok  a camera connecting after 45 s raises nothing; one that never connects is offline after 60 s")


def test_flaky_camera_is_one_incident():
    now = [0.0]; box = Box()
    w = CameraWatchdog(["cam05"], box, offline_after_s=15, startup_grace_s=0, steady_s=10, clock=lambda: now[0])
    def run(until, sending):
        while now[0] < until:
            if sending: w.seen(0)
            w.check(); now[0] += 0.5
    run(10, True); run(30, False)           # drops: offline
    for _ in range(5):                      # then 3 s of video, 10 s gone, five times (a bad cable)
        run(now[0] + 3, True); run(now[0] + 10, False)
    run(now[0] + 30, True)                  # finally steady
    got = [e["class"] for e in box.events]
    assert got == ["camera_offline", "camera_online"], got
    assert box.events[0]["incident"] == box.events[1]["incident"]
    print(f"ok  a flaky camera (5 blips) is one incident: offline, then online only after 10 s of steady video "
          f"(offline for {box.events[1]['extra']['offline_for_s']} s)")


def test_health_report_survives_a_failing_value():
    def broken():
        raise RuntimeError("database is locked")
    r = HealthReporter.__new__(HealthReporter)  # no thread, no hub: just the report
    r.node_id, r.site_id, r.started, r.data_dir, r.gpu_load, r.temps = "pilot-01", "camp", 0, "/", None, {}
    r.status = {"cameras_fps": lambda: {"cam00": 5.0}, "unsent_alerts": broken, "outbox_mb": lambda: 12.5}
    h = r.report()
    assert h["cameras_fps"] == {"cam00": 5.0} and h["outbox_mb"] == 12.5 and "unsent_alerts" not in h
    assert h["health_errors"] == ["unsent_alerts"] and "memory_used_pct" in h and "disk_free_gb" in h
    print(f"ok  one failing value: the report still goes, with health_errors {h['health_errors']}")


def test_slow_camera():
    box = Box()
    s = SlowCameras({"cam00": 10, "cam01": 5}, box, share=0.9, slow_after_s=120, steady_s=60)
    t = 0
    def run(seconds, fps, offline=()):
        nonlocal t
        for n in range(seconds // 10):  # the node measures fps every 10 s
            s.check({c: (v[n % len(v)] if isinstance(v, list) else v) for c, v in fps.items()}, t, offline); t += 10
    run(300, {"cam00": 10.2, "cam01": 4.9})                       # normal: 4.9 is within 90% of 5
    run(30, {"cam00": 5.0, "cam01": 4.9})                         # one short dip: the 2 min average stays up
    run(100, {"cam00": 10.0, "cam01": 4.9})
    assert box.events == [], box.events
    run(150, {"cam00": 10.0, "cam01": [4.3, 4.6, 4.4, 4.5, 4.2]})  # hovering around 4.5: slow on average
    assert s.now_below.get("cam01") in ([4.3, 5], [4.6, 5], [4.4, 5], [4.2, 5], None)
    run(200, {"cam00": 0.0, "cam01": 5.0}, offline={"cam00"})     # cam00 offline: the watchdog's job, nothing here
    run(40, {"cam00": 4.0, "cam01": 5.0})                         # back but slow for only 40 s: not yet
    run(60, {"cam00": 10.0, "cam01": 5.0})
    got = [(e["camera_id"], e["class"], e["incident"]) for e in box.events]
    assert [g[:2] for g in got] == [("cam01", "camera_slow"), ("cam01", "camera_slow_end")], got
    assert got[0][2] == got[1][2], "one incident"
    assert box.events[0]["extra"]["target_fps"] == 5 and box.events[0]["extra"]["fps"] < 4.5
    print("ok  slow camera: 2 min median under 90% of its fps -> camera_slow, also when readings hover around the "
          "line; back (median) for 1 min -> camera_slow_end (one incident, no flapping); a 30 s dip or offline time "
          "raises nothing")


def run():
    test_slow_start_is_not_offline(); test_flaky_camera_is_one_incident(); test_health_report_survives_a_failing_value()
    test_slow_camera()
    print("PASS: no false offline at start-up, flaky cameras are one incident, health reports always go, "
          "slow cameras are seen")


if __name__ == "__main__":
    run()
