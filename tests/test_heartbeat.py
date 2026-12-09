"""Heartbeat and watchdog: a frozen main loop must end the process (so Docker restarts it), a slow start or a clock
jump must not, and the HEALTHCHECK command must tell fresh from old or missing. Run: python3 -m tests.test_heartbeat"""
import os, tempfile, threading, time

from node.monitoring import heartbeat as hb


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_beat_and_stale():
    path = os.path.join(tempfile.mkdtemp(), "hb")
    open(path, "w").write("old run\n")
    clock = Clock()
    h = hb.Heartbeat(path, max_age_s=60, clock=clock)
    assert not os.path.exists(path), "an old run's file must never pass for this run's heartbeat"
    clock.t += 3600
    assert not h.stale(), "not armed before the first beat: a slow start (engines loading) is not a freeze"
    h.beat()
    assert os.path.exists(path) and hb.fresh(path, 60)
    clock.t += 59
    assert not h.stale()
    clock.t += 2
    assert h.stale(), "61 s without a beat is a frozen main loop"
    h.beat()
    assert not h.stale()
    print("ok  beat writes the file; armed only after the first beat; stale after 60 s without one")


def test_watchdog_ends_frozen_process():
    path = os.path.join(tempfile.mkdtemp(), "hb")
    clock, ended, logs = Clock(), threading.Event(), []
    h = hb.Heartbeat(path, max_age_s=60, clock=clock, on_stale=ended.set, log=logs.append)
    h.watch(every_s=0.05)
    h.beat()
    time.sleep(0.3)
    assert not ended.is_set(), "a beating loop is left alone"
    clock.t += 61  # the main loop stopped beating
    assert ended.wait(2), "the watchdog must end a process whose main loop stopped"
    assert "main loop silent" in logs[0], logs
    print(f"ok  watchdog ends the process when the main loop stops: '{logs[0][:70]}...'")


def test_watchdog_clock_is_monotonic():
    """The jetson's clock jumps ~7 min at boot when time sync starts: that must not look like a frozen loop."""
    h = hb.Heartbeat(os.path.join(tempfile.mkdtemp(), "hb"))
    assert h.clock is time.monotonic, "the watchdog must time with a clock that never jumps"
    print("ok  watchdog uses time.monotonic: a wall-clock jump at boot is not a freeze")


def test_healthcheck_command():
    d = tempfile.mkdtemp()
    path = os.path.join(d, "hb")
    assert not hb.fresh(path, 60), "missing file = unhealthy"
    open(path, "w").write("x")
    assert hb.fresh(path, 60)
    assert not hb.fresh(path, 60, now=time.time() + 61), "old file = unhealthy"
    print("ok  HEALTHCHECK: fresh file healthy, old or missing unhealthy")


def run():
    test_beat_and_stale(); test_watchdog_ends_frozen_process(); test_watchdog_clock_is_monotonic()
    test_healthcheck_command()
    print("PASS: a frozen main loop is noticed and restarted; slow starts and clock jumps are not")


if __name__ == "__main__":
    run()
