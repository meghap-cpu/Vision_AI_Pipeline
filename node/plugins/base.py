"""The plugin interface: what every use case receives and returns."""
from dataclasses import dataclass


@dataclass
class Obj:
    track_id: int
    class_id: int
    confidence: float
    box: tuple  # x1, y1, x2, y2 as fractions of the frame (0 to 1)
    source: int = 1  # which model produced it: 1 = person detector, 3 = PPE model
    keypoints: tuple = None  # pose: 17 joints (x, y, score) as fractions of the frame, if pose ran


@dataclass
class Frame:
    camera_id: str
    frame_num: int
    ts: float  # capture time, seconds since epoch; all timers use this, never frame counts
    objects: list
    pixels: object = None  # the plugin's zone, small and gray; only if it asked


class Plugin:
    """One instance per camera; keeps that camera's state between frames."""
    name = "base"
    needs_pixels = False
    pixel_mode = "gray"  # "gray" (small zone) or "color" (up to 512 px, for the VLM)
    pixels_every_s = 0.0  # 0 = every analysed frame
    pixel_max_width = 512  # colour pixels: widest size sent

    def __init__(self, camera_id: str, params: dict):
        self.camera_id, self.params = camera_id, params

    def on_frame(self, frame: Frame) -> list:
        """Return a list of events (empty when there is nothing to report)."""
        return []

    def stats(self):
        """Counts since the last call, for the health report ({name: number}), or None. Lets a quiet use case show
        it is working: frames looked at, things considered, things skipped."""
        return None


def iou(a, b):
    """Overlap of two boxes (x1, y1, x2, y2): shared area / combined area, 0 to 1."""
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    inter = max(w, 0.0) * max(h, 0.0)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


class Handover:
    """The tracker's IDs are guesses: a person hidden for a moment, or crossing someone, can come back with a new one,
    and the new ID can show up a frame before the old one is dropped. A new ID whose box overlaps (min_iou) where a
    person was, unseen now and for at most within_s, is that person: their state moves to the new ID, so their timers
    and open incident carry on. "New" = not known yet, or first seen under young_s ago and not busy (raised nothing:
    every alert takes longer than young_s). Best overlap first; each lost person is claimed once."""

    def __init__(self, within_s, young_s=1.0, min_iou=0.3):
        self.within_s, self.young_s, self.min_iou = within_s, young_s, min_iou
        self.first = {}  # track_id -> first seen, young IDs only (bounded: older ones are dropped)

    def __call__(self, states, objs, ts, seen, busy=lambda st: False, present=None, within=None):
        """states: {track_id: state} with the person's last "box" and, under `seen`, when they were last seen.
        objs: the candidates; present: every track ID on the frame (default: objs'), as someone still in view is
        not lost. within: a person's own window (default within_s), e.g. longer for someone already alarmed.
        Returns {new_id: old_id}."""
        present = {o.track_id for o in objs} if present is None else present
        for tid in present:
            self.first.setdefault(tid, ts)
        self.first = {t: f for t, f in self.first.items() if ts - f <= self.young_s}
        lost = [(tid, st) for tid, st in states.items()
                if tid not in present and "box" in st and ts - st[seen] <= (within(st) if within else self.within_s)]
        if not lost:
            return {}
        new = [o for o in objs if o.track_id not in states or (o.track_id in self.first and not busy(states[o.track_id]))]
        pairs = sorted(((iou(o.box, st["box"]), o.track_id, tid) for o in new for tid, st in lost), key=lambda p: -p[0])
        moved = {}
        for overlap, nid, old in pairs:
            if overlap < self.min_iou:
                break
            if nid not in moved and old not in moved.values():
                states[nid] = states.pop(old)  # a young ID's own short state is replaced
                moved[nid] = old
        return moved


def event(plugin, frame, cls, severity="info", confidence=0.0, track_id=None, incident=None, **extra):
    return {"use_case": plugin.name, "camera_id": frame.camera_id, "ts": frame.ts,
            "frame_num": frame.frame_num, "class": cls, "severity": severity,
            "confidence": round(float(confidence), 3), "track_id": track_id, "incident": incident, "extra": extra}
