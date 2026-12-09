"""Outbox + uploader against a pretend hub that goes down and refuses a photo. Run: python3 -m tests.test_delivery"""
import http.server, json, os, tempfile, threading, time

import numpy as np

from node.delivery.outbox import Outbox
from node.delivery.uploader import Uploader


class Hub:
    def __init__(self):
        self.events, self.photos, self.batches, self.refuse = [], [], [], set()
        self.reject = {}  # event_id -> how many more times the hub rejects it (like a bad value or a database hiccup)
        hub = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                if self.path == "/api/v1/events":
                    batch = json.loads(body); hub.batches.append([e["severity"] for e in batch])
                    no = [e["event_id"] for e in batch if hub.reject.get(e["event_id"], 0) > 0]
                    for eid in no: hub.reject[eid] -= 1
                    hub.events += [e["event_id"] for e in batch if e["event_id"] not in no]; code = 200
                    reply = {"accepted": len(batch) - len(no), "new": len(batch) - len(no),
                             "rejected": [{"event_id": eid, "error": "bad value"} for eid in no]}
                    self.send_response(code); self.end_headers(); self.wfile.write(json.dumps(reply).encode())
                    return
                else:
                    eid = self.path.rsplit("/", 1)[1]
                    code = 422 if eid in hub.refuse else 200
                    if code == 200: hub.photos.append(eid)
                self.send_response(code); self.end_headers()
            def log_message(self, *a): pass
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self):
        self.httpd.shutdown(); self.httpd.server_close()


def wait_for(cond, s=25):
    end = time.time() + s
    while time.time() < end:
        if cond(): return True
        time.sleep(0.2)
    return False


def ev(cls, sev, **x):
    return {"camera_id": "cam01", "use_case": "test", "class": cls, "severity": sev, "ts": time.time(),
            "confidence": np.float32(0.87), "track_id": np.int64(7), "extra": x}


def test_end_never_overtakes_start():
    d = tempfile.mkdtemp(); box = Outbox(os.path.join(d, "o.db"), "node-t", "camp")
    photo = os.path.join(d, "p.jpg"); open(photo, "wb").write(b"\xff\xd8 jpeg")
    def classes():
        return [r["class"] for r in box.pending()]
    def send():
        rows = box.pending(); box.mark_sent([r["event_id"] for r in rows]); return [r["class"] for r in rows]
    start = box.add(dict(ev("crowd_start", "warning"), incident="c1"))     # its photo is still being drawn
    box.add(dict(ev("crowd_end", "info"), incident="c1"))                  # a short incident: the end is ready at once
    box.add(ev("camera_offline", "warning"))                               # another incident, no photo coming
    other = box.add(dict(ev("no_vest", "warning"), incident="v1")); box.set_snapshot([other], photo)
    assert classes() == ["no_vest"], classes()  # crowd_end waits behind its start; offline waits its 10 s like before
    box.set_snapshot([start], photo)                                       # the photo arrives
    assert send() == ["crowd_start", "no_vest"] and send() == ["crowd_end"], "start first, its end in the next batch"
    up = box.add(dict(ev("at_height_entered", "warning"), incident="h1"))
    high = box.add(dict(ev("at_height_violation", "critical"), incident="h1"))  # escalation: critical, but second
    box.set_snapshot([high], photo)                                        # its photo is ready first,
    assert classes() == [], "the critical one still waits for the first alert of its incident"
    box.set_snapshot([up], photo)
    assert send() == ["at_height_entered"] and send() == ["at_height_violation"], "escalation keeps its order"
    print("ok  an incident's events leave in order: an end waits behind a start still waiting for its photo, "
          "an escalation behind its first alert; other incidents are not held up")


def test_rejected_events():
    d = tempfile.mkdtemp(); box = Outbox(os.path.join(d, "o.db"), "node-t", "camp")
    photo = os.path.join(d, "p.jpg"); open(photo, "wb").write(b"\xff\xd8 jpeg")
    hub = Hub()
    once, bad = box.add(ev("no_vest", "warning")), box.add(ev("man_down", "critical"))
    box.set_snapshot([bad], photo)
    hub.reject = {once: 1, bad: 99}       # once: a hiccup, fine on the retry; bad: the hub will never take it
    ok, end = box.add(ev("motion_start", "info")), box.add(dict(ev("crowd_end", "info"), incident="k"))
    up = Uploader(box, f"http://127.0.0.1:{hub.port}")
    assert wait_for(lambda: box.unsent() == 0, 15), f"still unsent: {box.unsent()}"
    assert {once, ok, end} <= set(hub.events), "a rejected event is sent again; the rest of the batch is kept"
    assert bad not in hub.events and up.events_refused == 1, (up.events_refused, hub.events)
    assert box.photos_waiting() == 0, "the given-up event's photo is not left waiting forever"
    assert box.delivered_snapshots(float("inf")) == [photo] and box.prune_sent(float("inf")) == 4, \
        "a given-up event (and its photo) is cleaned up like a sent one"
    hub.stop()
    print("ok  an event the hub rejects is sent again, given up after 3 tries and counted; nothing else is lost")


def run():
    test_end_never_overtakes_start()
    test_rejected_events()
    d = tempfile.mkdtemp(); box = Outbox(os.path.join(d, "o.db"), "node-t", "camp")
    photo = os.path.join(d, "p.jpg"); open(photo, "wb").write(b"\xff\xd8 jpeg")

    e_np = box.add(ev("no_vest", "info", score=np.float32(0.5), box=np.array([0.1, 0.2, 0.3, 0.4], np.float32)))
    print("ok  an event full of numpy values saved (it raised before)")

    hub = Hub(); up = Uploader(box, f"http://127.0.0.1:{hub.port}")
    bad, good = box.add(ev("spill_detected", "warning")), box.add(ev("man_down", "critical"))
    box.set_snapshot([bad], photo); box.set_snapshot([good], photo)
    hub.refuse.add(bad)
    assert wait_for(lambda: good in hub.photos and box.photos_waiting() == 0), "photos settled"
    assert {e_np, bad, good} <= set(hub.events), "all events delivered"
    assert bad not in hub.photos and up.photos_refused == 1
    print("ok  a photo the hub refuses is given up and counted; every event and the other photo still delivered")

    port = hub.port; hub.stop()                       # the hub goes down
    late = [box.add(ev(f"e{i}", ["info", "warning", "critical"][i % 3])) for i in range(120)]
    assert wait_for(lambda: box.oldest_unsent_s() >= 11, 20) and box.unsent() == 120  # past the 10 s photo wait
    print(f"ok  hub down: 120 alerts wait, oldest {box.oldest_unsent_s()} s, nothing sent, nothing lost")
    hub = Hub.__new__(Hub); Hub.__init__(hub)        # back up, on a new port: point the uploader at it
    up.url = f"http://127.0.0.1:{hub.port}"
    assert wait_for(lambda: box.unsent() == 0, 30), f"still unsent: {box.unsent()}"
    first = hub.batches[0]
    assert first[:40] == ["critical"] * 40 and first[40:] == ["warning"] * 10, first
    print(f"ok  hub back: all 120 delivered in {len(hub.batches)} batches, the first one 40 critical + 10 warning")

    box.set_snapshot([late[0]], photo); hub.stop()   # a late photo while the hub is down
    assert box.delivered_snapshots(float("inf")) == [], "retention must not delete a photo still waiting to upload"
    print("ok  retention keeps a photo that is still waiting to upload")
    print("PASS: numpy-safe events; refused photos never block; backlog sent critical first; waiting photos kept")


if __name__ == "__main__":
    run()
