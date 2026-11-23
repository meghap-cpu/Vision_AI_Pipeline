"""Raises camera_offline / camera_online health events, so a dead camera is never silent; and camera_slow /
camera_slow_end, so a node at its limit is not silent either."""
import time
from collections import deque


class CameraWatchdog:
    def __init__(self, camera_ids, outbox, offline_after_s=15.0, startup_grace_s=60.0, steady_s=10.0, clock=time.time):
        self.ids, self.outbox, self.offline_after = camera_ids, outbox, offline_after_s
        self.startup_grace, self.steady, self.clock = startup_grace_s, steady_s, clock
        self.started = now = clock()
        self.last_seen = [now] * len(camera_ids)
        self.offline_since = [None] * len(camera_ids)
        self.back_since = [None] * len(camera_ids)  # an offline camera's video came back at: online after steady_s

    def seen(self, i):
        # Called from the video thread: one number written, nothing more.
        self.last_seen[i] = self.clock()

    def check(self):
        """Called from the main loop; stores and returns any state changes."""
        now, events = self.clock(), []
        # at start-up cameras connect one by one (~3 s each): only the grace period counts as silence until then
        limit = self.startup_grace if now - self.started < self.startup_grace else self.offline_after
        for i, cam in enumerate(self.ids):
            silent = now - self.last_seen[i]
            if self.offline_since[i] is None:
                if silent > limit:
                    self.offline_since[i], self.back_since[i] = self.last_seen[i], None
                    events.append(self._event(cam, "camera_offline", "warning", now,
                                              f"offline:{int(self.offline_since[i])}", silent_s=round(silent, 1)))
            elif silent < 2.0:  # video again: online only once it has been steady for steady_s
                if self.back_since[i] is None:
                    self.back_since[i] = now
                elif now - self.back_since[i] >= self.steady:
                    since, down = self.offline_since[i], round(self.back_since[i] - self.offline_since[i], 1)
                    self.offline_since[i] = self.back_since[i] = None
                    events.append(self._event(cam, "camera_online", "info", now, f"offline:{int(since)}",
                                              offline_for_s=down))
            else:
                self.back_since[i] = None  # a blip: still the same offline incident
        for ev in events:
            self.outbox.add(ev)
        return events

    @staticmethod
    def _event(cam, cls, severity, ts, incident, **extra):
        return {"use_case": "health", "camera_id": cam, "ts": ts, "class": cls, "severity": severity, "incident": incident,
                "confidence": 1.0, "track_id": None, "extra": extra}


class SlowCameras:
    """Raises camera_slow / camera_slow_end: a camera whose median fps over slow_after_s is under `share` of its
    analysis_fps, and back at speed (median over steady_s) after that. The median, not "every reading below" or the
    average: readings hovering around the line (4.4, 4.6, 4.3 for a 5 fps camera) are slow, one short dip is not.
    The history starts again after each change, so it can't flap. Frames never taken in are not "dropped", so without
    this a node at its limit looks healthy (stress test: a 10 fps camera ran at 5 fps with 0 dropped frames).
    Offline cameras are the watchdog's: their history also starts again when they are back."""

    def __init__(self, targets, outbox, share=0.9, slow_after_s=120.0, steady_s=60.0):
        self.targets, self.outbox, self.share = targets, outbox, share  # targets: {camera: analysis_fps}
        self.slow_after, self.steady = slow_after_s, steady_s
        self.hist = {cam: deque() for cam in targets}  # camera -> (time, fps) readings, bounded by the longer window
        self.slow = {}  # camera -> open incident
        self.now_below = {}  # for the health report: camera -> [fps, target] for cameras under speed right now

    def _median(self, cam, now, window):
        """Median fps over the last `window` seconds, or None until there is that much history."""
        h = self.hist[cam]
        if not h or h[0][0] > now - window:
            return None
        vals = sorted(f for t, f in h if t > now - window)
        return vals[len(vals) // 2] if vals else None

    def check(self, fps, now, offline=()):
        """fps: {camera: frames per second over the last period}. Stores and returns any state changes."""
        events, self.now_below = [], {}
        for cam, target in self.targets.items():
            f, h = fps.get(cam), self.hist[cam]
            if f is None or cam in offline:
                h.clear()
                continue
            h.append((now, f))
            while h and h[0][0] < now - max(self.slow_after, self.steady) - 30:
                h.popleft()
            line = self.share * target
            if f < line:
                self.now_below[cam] = [f, target]
            if cam not in self.slow:
                avg = self._median(cam, now, self.slow_after)
                if avg is not None and avg < line:
                    h.clear()  # "back" is judged on readings from now on only
                    self.slow[cam] = key = f"slow:{int(now - self.slow_after)}"
                    events.append(CameraWatchdog._event(cam, "camera_slow", "warning", now, key, fps=round(avg, 1),
                                                        target_fps=target, over_s=self.slow_after))
            else:
                avg = self._median(cam, now, self.steady)
                if avg is not None and avg >= line:
                    h.clear()  # a new slow spell needs a full slow_after_s of its own
                    events.append(CameraWatchdog._event(cam, "camera_slow_end", "info", now, self.slow.pop(cam),
                                                        fps=round(avg, 1), target_fps=target))
        for ev in events:
            self.outbox.add(ev)
        return events
