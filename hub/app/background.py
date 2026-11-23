"""Hub background jobs.
1. Kafka publisher: new alerts go to KAFKA_TOPIC (default safety.alerts) in CampNeuron's format, each marked
   published only after Kafka confirms it (acks=all). Kafka down: they wait in Postgres and are retried.
   Each message carries its event_id, so a rare re-send can be recognised as a duplicate.
2. Node monitor: a node whose health reports stop for NODE_DOWN_AFTER_S raises node_down (critical);
   its next report raises node_up, which closes the incident.
Incidents whose end can no longer come are closed with incident_closed (an end like any other, sent to Kafka):
after a node restart (why: node_restart), a schedule pause or a plugin reset (why: schedule_paused / plugin_reset),
and by an operator after review (why: reviewed)."""
import json
import os
import shutil
from pathlib import Path
import threading
import time
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import failover
from .alert_format import to_safety_alert

BOOTSTRAP = os.environ.get("KAFKA_BOOTSTRAP", "")
TOPIC = os.environ.get("KAFKA_TOPIC", "safety.alerts")
HEALTH_TOPIC = os.environ.get("KAFKA_HEALTH_TOPIC", "vision.health")
HEALTH_EVERY_S = int(os.environ.get("HEALTH_EVERY_S", "60"))
PUBLIC_URL = os.environ.get("HUB_PUBLIC_URL", "http://localhost:8100").rstrip("/")
SITE_TZ = ZoneInfo(os.environ.get("SITE_TZ", "UTC"))
DOWN_AFTER_S = int(os.environ.get("NODE_DOWN_AFTER_S", "120"))
PHOTO_WAIT_S = float(os.environ.get("PHOTO_WAIT_S", "3"))  # an alert waits this long at most for its photo
# Clean-up (3rd background job): evidence photos and old events, like the nodes' own retention
EVIDENCE = Path(os.environ.get("EVIDENCE_DIR", "/data/evidence"))
CONFIGS = Path(os.environ.get("CONFIG_DIR", "/data/configs"))
EVIDENCE_KEEP_DAYS = float(os.environ.get("EVIDENCE_KEEP_DAYS", "30"))
EVIDENCE_MAX_GB = float(os.environ.get("EVIDENCE_MAX_GB", "20"))
EVENTS_KEEP_DAYS = float(os.environ.get("EVENTS_KEEP_DAYS", "90"))
RECENT_S = 3600  # photos from the last hour are never deleted, even over the cap
HUB_ID = os.environ.get("HUB_ID", "hub")
DISK_WARN_GB = float(os.environ.get("HUB_DISK_WARN_GB", "2"))  # hub's own disk alert; 0 = off
ENDS = ["motion_end", "crowd_end", "object_removed", "man_down_end", "fire_smoke_end", "at_height_end", "node_up", "camera_online", "vlm_up", "disk_ok", "storage_ok", "spill_end",
        "no_hardhat_end", "no_vest_end", "incident_closed", "camera_slow_end"]
# Incidents the hub raises itself, with their own ends: its disk (camera "hub") and node_down / failover (camera
# "node", like the node's own vlm_down, disk_low, settings_* and engine_missing, which DO close on a restart)
HUB_CAMERA, HUB_CLASSES = "hub", ["node_down", "failover"]
LEVEL = "max(CASE severity WHEN 'critical' THEN 2 WHEN 'warning' THEN 1 ELSE 0 END)"


def close_open(c, why, before, node_id=None, camera_id=None, use_case=None, publish=True, **extra):
    """Every start needs an end, also when its end can no longer come. Closes the open incidents (warning or critical,
    no end yet) whose last event is before `before`, for one node / camera / use case if given, with one
    incident_closed each (why, plus extra). publish=False: closed in the hub only, nothing sent to Kafka.
    The hub's own incidents (node_down, its disk) are left alone: they have their own ends. Returns how many."""
    where = ["camera_id <> %(hub)s"]
    args = {"hub": HUB_CAMERA, "hub_classes": HUB_CLASSES, "ends": ENDS, "before": before}
    for col, val in (("node_id", node_id), ("camera_id", camera_id), ("use_case", use_case)):
        if val is not None:
            where.append(f"{col} = %({col})s")
            args[col] = val
    rows = c.execute(f"""
        SELECT incident_id, min(site_id) AS site_id, min(node_id) AS node_id, min(camera_id) AS camera_id,
               min(use_case) AS use_case, min(rule) AS rule, min(instance) AS instance
        FROM events WHERE {' AND '.join(where)} GROUP BY incident_id
        HAVING NOT bool_or(class = ANY(%(ends)s)) AND NOT bool_or(class = ANY(%(hub_classes)s))
           AND {LEVEL} >= 1 AND max(ts) < %(before)s""", args).fetchall()
    for r in rows:
        _closed_event(c, r, publish, why=why, **extra)
    return len(rows)


def _closed_event(c, r, publish, **extra):
    c.execute("INSERT INTO events (event_id, incident_id, ts, site_id, node_id, camera_id, use_case, class, severity, "
              "confidence, extra, rule, instance, published) "
              "VALUES (%s, %s, now(), %s, %s, %s, %s, 'incident_closed', 'info', 1.0, %s, %s, %s, %s)",
              (uuid.uuid4(), r["incident_id"], r["site_id"], r["node_id"], r["camera_id"], r["use_case"],
               json.dumps(extra, default=str), r["rule"], r["instance"], not publish))


def close_incident(c, incident_id, by, note=""):
    """An operator closes an incident after review (e.g. worker at height that reached high). Returns "closed",
    "already_closed" or None (no such incident)."""
    r = c.execute("SELECT incident_id, min(site_id) AS site_id, min(node_id) AS node_id, min(camera_id) AS camera_id, "
                  "min(use_case) AS use_case, min(rule) AS rule, min(instance) AS instance, "
                  "bool_or(class = ANY(%s)) AS closed FROM events WHERE incident_id = %s GROUP BY incident_id",
                  (ENDS, incident_id)).fetchone()
    if r is None:
        return None
    if r["closed"]:
        return "already_closed"
    _closed_event(c, r, True, why="reviewed", by=by, note=note)
    return "closed"


def node_started(report):
    """When the node's process started, by its own clock (the same clock as its events): time - uptime_s."""
    try:
        return datetime.fromisoformat(report["time"]) - timedelta(seconds=float(report["uptime_s"]))
    except (KeyError, TypeError, ValueError):
        return None


def restarted(before, report):
    """True when the node's uptime went down between two health reports: it restarted and its plugins forgot what
    was open."""
    try:
        return float(report["uptime_s"]) < float(before["uptime_s"])
    except (KeyError, TypeError, ValueError):
        return False


def node_event(c, node_id, site_id, cls, severity, since, extra):
    c.execute("INSERT INTO events (event_id, incident_id, ts, site_id, node_id, camera_id, use_case, class, severity, "
              "confidence, extra) VALUES (%s, %s, now(), %s, %s, 'node', 'health', %s, %s, 1.0, %s)",
              (uuid.uuid4(), f"{node_id}:health:node_down:{int(since.timestamp())}", site_id, node_id, cls, severity,
               json.dumps(extra)))


def _message(r):
    e = dict(r, event_id=str(r["event_id"]), timestamp=r["ts"].astimezone(SITE_TZ).isoformat(timespec="seconds"))
    return to_safety_alert(e, evidence_base=f"{PUBLIC_URL}/api/v1/evidence/")


def ready(c, limit=200):
    """Unpublished events ready for Kafka, oldest first (info noise is marked published, never sent). An alert whose
    photo is on its way (the node said so; it comes ~15 ms later, at worst ~1 s) waits for it, at most PHOTO_WAIT_S,
    so the message carries its snapshot link; later events of the same incident wait behind it, so Kafka never gets
    an end before its start."""
    c.execute("UPDATE events SET published = true WHERE NOT published "
              "AND severity NOT IN ('warning', 'critical') AND NOT (class = ANY(%s))", (ENDS,))
    return c.execute("""
        SELECT * FROM events e WHERE NOT published AND NOT EXISTS (
          SELECT 1 FROM events w WHERE w.incident_id = e.incident_id AND NOT w.published AND w.photo_expected
            AND NOT w.has_evidence AND w.received <= e.received AND w.received > now() - make_interval(secs => %s))
        ORDER BY received LIMIT %s""", (PHOTO_WAIT_S, limit)).fetchall()


def _publisher(pool):
    from confluent_kafka import Producer
    producer = Producer({"bootstrap.servers": BOOTSTRAP, "acks": "all", "enable.idempotence": True,
                         "message.timeout.ms": 20000, "linger.ms": 50})
    reachable = None
    while True:
        try:
            with pool.connection() as c:
                rows = ready(c)
            if not rows:
                time.sleep(1)
                continue
            done = []
            for r in rows:
                producer.produce(TOPIC, key=r["incident_id"], value=json.dumps(_message(r), ensure_ascii=False, default=str),
                                 on_delivery=lambda err, msg, eid=r["event_id"]: err is None and done.append(eid))
            producer.flush(25)
            if done:
                with pool.connection() as c:
                    c.execute("UPDATE events SET published = true WHERE event_id = ANY(%s)", (done,))
            ok = len(done) == len(rows)
            if ok != reachable:
                print(f"kafka: publishing to {TOPIC} at {BOOTSTRAP}" if ok else
                      f"kafka: cannot reach {BOOTSTRAP}; {len(rows) - len(done)} alerts waiting", flush=True)
                reachable = ok
            if not ok:
                time.sleep(5)
        except Exception as e:
            print(f"kafka publisher: {type(e).__name__}: {str(e)[:150]}", flush=True)
            time.sleep(5)


def _failover_event(c, n):
    """Says who now watches a down node's cameras, and which are not watched at all (warning)."""
    down = {r["node_id"] for r in c.execute("SELECT node_id FROM nodes WHERE down_since IS NOT NULL").fetchall()}
    try:
        spare, covered, left = failover.plan(n["node_id"], CONFIGS, down)
    except Exception as e:
        print(f"failover: {type(e).__name__}: {str(e)[:150]}", flush=True)
        return
    if not spare and not left:
        return  # no failover set up for this node
    node_event(c, n["node_id"], n["site_id"], "failover", "warning" if left else "info", n["last_seen"],
               {"spare": spare, "covered": covered, "not_covered": left})
    print(f"failover: {n['node_id']} -> {spare}: {len(covered)} cameras covered, {len(left)} not covered", flush=True)


def _monitor(pool):
    while True:
        try:
            with pool.connection() as c:
                silent = c.execute("SELECT node_id, site_id, last_seen FROM nodes WHERE down_since IS NULL "
                                   "AND last_seen < now() - make_interval(secs => %s)", (DOWN_AFTER_S,)).fetchall()
                for n in silent:
                    c.execute("UPDATE nodes SET down_since = last_seen WHERE node_id = %s", (n["node_id"],))
                    node_event(c, n["node_id"], n["site_id"], "node_down", "critical", n["last_seen"],
                               {"last_seen": n["last_seen"].isoformat(), "down_after_s": DOWN_AFTER_S})
                    print(f"node {n['node_id']}: DOWN (no health report since {n['last_seen']:%H:%M:%S})", flush=True)
                    _failover_event(c, n)
        except Exception as e:
            print(f"node monitor: {type(e).__name__}: {str(e)[:150]}", flush=True)
        time.sleep(15)


def _drop_evidence(c, ids):
    """Deletes these events' photos and marks them as having none. Returns bytes freed."""
    freed = 0
    for i in ids:
        f = EVIDENCE / f"{i}.jpg"
        try:
            freed += f.stat().st_size
            f.unlink()
        except FileNotFoundError:
            pass
    c.execute("UPDATE events SET has_evidence = false WHERE event_id = ANY(%s::uuid[])", (ids,))
    return freed


def evidence_bytes():
    with os.scandir(EVIDENCE) as it:
        return sum(e.stat().st_size for e in it if e.is_file())


def retention_once(pool):
    """1. photos of sent alerts older than EVIDENCE_KEEP_DAYS; 2. while photos exceed EVIDENCE_MAX_GB, the oldest
    photos of sent alerts (never from the last hour); 3. sent events older than EVENTS_KEEP_DAYS.
    A photo whose alert is not yet in Kafka is never deleted: CampNeuron will still need it."""
    stats = {"photos_deleted": 0, "gb_freed": 0.0, "events_deleted": 0}
    with pool.connection() as c:
        old = [r["event_id"] for r in c.execute(
            "SELECT event_id::text AS event_id FROM events WHERE has_evidence AND published "
            "AND ts < now() - make_interval(secs => %s)", (EVIDENCE_KEEP_DAYS * 86400,)).fetchall()]
        if old:
            stats["gb_freed"] += _drop_evidence(c, old) / 1e9
            stats["photos_deleted"] += len(old)
        size, cap = evidence_bytes(), EVIDENCE_MAX_GB * 1e9
        while size > cap:
            batch = [r["event_id"] for r in c.execute(
                "SELECT event_id::text AS event_id FROM events WHERE has_evidence AND published "
                "AND ts < now() - make_interval(secs => %s) ORDER BY ts LIMIT 500", (RECENT_S,)).fetchall()]
            if not batch:
                break  # what is left is unsent or from the last hour: kept
            take = []
            for i in batch:  # oldest first, and stop as soon as we are under the cap
                if size <= cap:
                    break
                try:
                    size -= (EVIDENCE / f"{i}.jpg").stat().st_size
                except FileNotFoundError:
                    pass
                take.append(i)
            stats["gb_freed"] += _drop_evidence(c, take) / 1e9
            stats["photos_deleted"] += len(take)
        stats["events_deleted"] = c.execute(
            "DELETE FROM events WHERE published AND NOT has_evidence AND ts < now() - make_interval(secs => %s)",
            (EVENTS_KEEP_DAYS * 86400,)).rowcount
    stats["gb_freed"] = round(stats["gb_freed"], 2)
    stats["photos_gb_now"] = round(evidence_bytes() / 1e9, 2)
    return stats


def hub_event(c, cls, severity, incident, extra):
    c.execute("INSERT INTO events (event_id, incident_id, ts, node_id, camera_id, use_case, class, severity, "
              "confidence, extra) VALUES (%s, %s, now(), %s, 'hub', 'health', %s, %s, 1.0, %s)",
              (uuid.uuid4(), incident, HUB_ID, cls, severity, json.dumps(extra)))


def disk_check(pool, free_bytes=None):
    """The hub's own disk: disk_low (warning) under DISK_WARN_GB free, disk_ok (same incident) once 0.5 GB over.
    The open/closed state is read from the events table, so a hub restart never repeats the alert."""
    if DISK_WARN_GB <= 0:
        return None
    free = shutil.disk_usage(EVIDENCE).free if free_bytes is None else free_bytes
    with pool.connection() as c:
        last = c.execute("SELECT class, incident_id FROM events WHERE camera_id = 'hub' AND class IN ('disk_low', 'disk_ok') "
                         "ORDER BY ts DESC, received DESC LIMIT 1").fetchone()
        low_open, gb = last is not None and last["class"] == "disk_low", round(free / 1e9, 2)
        if not low_open and free < DISK_WARN_GB * 1e9:
            hub_event(c, "disk_low", "warning", f"{HUB_ID}:health:disk_low:{uuid.uuid4().hex[:12]}", {"free_gb": gb})
            return "disk_low"
        if low_open and free >= (DISK_WARN_GB + 0.5) * 1e9:
            hub_event(c, "disk_ok", "info", last["incident_id"], {"free_gb": gb})
            return "disk_ok"
    return None


def _retention(pool):
    print(f"retention: photos {EVIDENCE_KEEP_DAYS:g} days / {EVIDENCE_MAX_GB:g} GB, events {EVENTS_KEEP_DAYS:g} days; "
          "photos of unsent alerts are never deleted", flush=True)
    while True:
        try:
            d = disk_check(pool)
            if d:
                print(f"hub disk: {d}", flush=True)
        except Exception as e:
            print(f"hub disk: {type(e).__name__}: {str(e)[:150]}", flush=True)
        try:
            s = retention_once(pool)
            if s["photos_deleted"] or s["events_deleted"]:
                print(f"retention: {s}", flush=True)
        except Exception as e:
            print(f"retention: {type(e).__name__}: {str(e)[:150]}", flush=True)
        time.sleep(600)


def health_message(r):
    """vision.health message for one jetson, from its latest stored report (see the Kafka contract)."""
    rep = dict(r.get("report") or {})
    when = rep.get("time")
    try:  # the jetson's own clock (IST) -> site time, like the alerts
        when = datetime.fromisoformat(when).astimezone(SITE_TZ).isoformat(timespec="seconds")
    except (TypeError, ValueError):
        pass  # missing or odd: passed on as it is
    msg = {"node": r["node_id"], "site": r.get("site_id") or rep.get("site_id"), "time": when,
           "status": "down" if r.get("down_since") else "up"}
    msg.update({k: v for k, v in rep.items() if k not in ("node_id", "site_id", "time")})
    return msg


def _health_publisher(pool):
    """4th job: every HEALTH_EVERY_S, each jetson's latest health report to HEALTH_TOPIC (latest only: if Kafka is
    down, the next round simply sends newer reports, nothing piles up)."""
    from confluent_kafka import Producer
    producer = Producer({"bootstrap.servers": BOOTSTRAP, "acks": "1"})
    print(f"kafka: jetson health to {HEALTH_TOPIC} every {HEALTH_EVERY_S} s", flush=True)
    while True:
        try:
            with pool.connection() as c:
                rows = c.execute("SELECT node_id, site_id, down_since, report FROM nodes").fetchall()
            for r in rows:
                producer.produce(HEALTH_TOPIC, key=r["node_id"], value=json.dumps(health_message(r), default=str))
            producer.flush(10)
        except Exception as e:
            print(f"health publisher: {type(e).__name__}: {str(e)[:150]}", flush=True)
        time.sleep(HEALTH_EVERY_S)


def start(pool):
    threading.Thread(target=_monitor, args=(pool,), daemon=True).start()
    threading.Thread(target=_retention, args=(pool,), daemon=True).start()
    if BOOTSTRAP:
        threading.Thread(target=_publisher, args=(pool,), daemon=True).start()
        threading.Thread(target=_health_publisher, args=(pool,), daemon=True).start()
    else:
        print("kafka: KAFKA_BOOTSTRAP not set, alerts are not published", flush=True)
