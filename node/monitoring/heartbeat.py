"""Heartbeat and self-watchdog: notice when the node's main loop is frozen.
A frozen loop never exits, so Docker's restart policy never acts, and the health thread (its own thread) would keep
sending the last numbers it saw: the node would look fine. So:
- the main loop calls beat() every few seconds: the time goes to a file in memory (/dev/shm: no disk wear);
- a watchdog thread checks the last beat: none for max_age_s -> the whole process ends (exit 1), Docker restarts it;
- Docker's HEALTHCHECK (and later Kubernetes' liveness probe) reads the same file:
      python3 -m node.monitoring.heartbeat      exit 0 if the last beat is fresh, 1 if old or missing.
The watchdog arms at the first beat, so a slow start (engines loading) is never a freeze; the HEALTHCHECK's start
period covers start-up. The watchdog times with time.monotonic: the jetson's clock jumps ~7 min at boot when time
sync starts, and that must not look like a frozen loop."""
import os
import sys
import threading
import time

PATH = os.environ.get("VP_HEARTBEAT", "/dev/shm/vp-heartbeat")
MAX_AGE_S = 60.0


class Heartbeat:
    def __init__(self, path=PATH, max_age_s=MAX_AGE_S, clock=time.monotonic, on_stale=None, log=print):
        self.path, self.max_age, self.clock, self.log = path, max_age_s, clock, log
        self.on_stale = on_stale or (lambda: os._exit(1))  # sys.exit in a thread would end only that thread
        self.last = None  # not armed until the first beat
        try:
            os.remove(path)  # an old run's file must never pass for this run's heartbeat
        except FileNotFoundError:
            pass

    def beat(self):
        self.last = self.clock()
        with open(self.path + ".tmp", "w") as f:
            f.write(f"{time.time():.0f}\n")
        os.replace(self.path + ".tmp", self.path)  # never half-written
        return True  # a GLib timer that returns True keeps running

    def stale(self):
        return self.last is not None and self.clock() - self.last > self.max_age

    def watch(self, every_s=5.0):
        def loop():
            while not self.stale():
                time.sleep(every_s)
            self.log(f"watchdog: main loop silent for {self.clock() - self.last:.0f} s (limit {self.max_age:.0f} s): "
                     "ending the process so Docker restarts the node")
            self.on_stale()
        threading.Thread(target=loop, daemon=True, name="watchdog").start()


def fresh(path=PATH, max_age_s=MAX_AGE_S, now=None):
    """True if the heartbeat file was written under max_age_s ago (missing = False)."""
    try:
        return (time.time() if now is None else now) - os.path.getmtime(path) < max_age_s
    except OSError:
        return False


if __name__ == "__main__":
    sys.exit(0 if fresh() else 1)
