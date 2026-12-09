"""Sends realistic events through the real node/delivery/uploader.py to a hub, then checks what the hub reports.
Usage: python tools/hub_smoke_test.py [HUB_URL]   (no Jetson or DeepStream needed)"""
import json, os, shutil, sys, time, urllib.request
import cv2, numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from node.delivery.outbox import Outbox
from node.delivery.uploader import Uploader

hub = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8100"
get = lambda path: json.loads(urllib.request.urlopen(hub + path, timeout=10).read())
work = "/tmp/hub_smoke"; shutil.rmtree(work, ignore_errors=True); os.makedirs(work)
box = Outbox(f"{work}/outbox.db", "pc-test", "camp-01")
now = time.time()
story = [  # (seconds ago, camera, use case, class, severity, incident key, snapshot?)
    (40, "cam13", "worker_at_height", "at_height_violation", "warning", "7@1", True),
    (35, "cam13", "worker_at_height", "at_height_critical", "critical", "7@1", True),
    (20, "cam13", "worker_at_height", "at_height_end", "info", "7@1", False),
    (30, "cam11", "fire_smoke", "fire_smoke_start", "critical", "f1", True),
    (25, "cam03", "crowd", "crowd_start", "warning", "c1", True),
    (10, "cam03", "crowd", "crowd_end", "info", "c1", False),
    (15, "cam05", "health", "camera_offline", "warning", None, False),
]
for ago, cam, uc, cls, sev, key, snap in story:
    eid = box.add({"camera_id": cam, "use_case": uc, "class": cls, "severity": sev, "ts": now - ago,
                   "incident": key, "confidence": 0.9, "extra": {"note": "smoke test"}})
    if snap:
        img = np.full((360, 640, 3), 60, np.uint8)
        cv2.putText(img, f"{uc}: {cls}", (20, 180), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 255, 255), 2)
        path = f"{work}/{eid}.jpg"; cv2.imwrite(path, img); box.set_snapshot([eid], path)

up = Uploader(box, hub)
for _ in range(30):
    if box.unsent() == 0:
        break
    time.sleep(1)
print("1. delivered:", box.unsent() == 0, f"({len(story)} events, {box.unsent()} unsent)")
print("2. health:", get("/health"))
inc = get("/api/v1/incidents?status=all&hours=1")
mine = [i for i in inc if i["incident_id"].startswith("pc-test:") or i["camera_id"] == "cam05"]
for i in mine:
    print(f"   {i['use_case']:16s} {i['camera_id']}  level={i['level']:8s} closed={i['closed']!s:5s} "
          f"events={i['events']} latest={i['latest_class']}  snapshot={'yes' if i['evidence_url'] else 'no'}")
wah = next(i for i in mine if i["use_case"] == "worker_at_height")
print("3. escalation kept as one incident:", wah["events"] == 3 and wah["level"] == "critical" and wah["closed"])
img = urllib.request.urlopen(hub + wah["evidence_url"], timeout=10)
print("4. snapshot served:", img.status == 200 and img.headers["Content-Type"] == "image/jpeg")
open_now = [i["use_case"] for i in get("/api/v1/incidents?status=open&hours=1") if i in mine or i["camera_id"] in ("cam11", "cam05")]
print("5. still open:", sorted(set(open_now)), "(expected fire_smoke and health)")
before = get(f"/api/v1/incidents/{wah['incident_id']}")["events"]
with box._db() as db:
    db.execute("UPDATE events SET sent = 0")  # send everything again, as after a lost reply
for _ in range(20):
    if box.unsent() == 0:
        break
    time.sleep(1)
after = get(f"/api/v1/incidents/{wah['incident_id']}")["events"]
print("6. re-send created no duplicates:", len(before) == len(after) == 3)
