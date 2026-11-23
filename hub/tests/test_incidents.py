"""Closing incidents whose end can no longer come. Needs a scratch database (never the live one): run in the hub
container with DATABASE_URL pointing at vision_test, e.g.
  docker compose run --rm --no-deps -v ./app:/app/app -v ./tests:/app/tests api-dashboard \
    sh -c 'DATABASE_URL=${DATABASE_URL%/*}/vision_test python -m tests.test_incidents'"""
import json
import os
import uuid
from datetime import datetime, timedelta, timezone

import psycopg
from psycopg.rows import dict_row

from app import background
from app.main import SCHEMA

URL = os.environ["DATABASE_URL"]
assert URL.rsplit("/", 1)[1] == "vision_test", "tests only run on the scratch database vision_test"
T0 = datetime(2026, 11, 19, 10, 0, tzinfo=timezone.utc)


def add(c, incident, cls, severity, ts, node="n1", camera="cam1", use_case="motion", published=True, ago_s=0,
        photo_expected=False):
    eid = uuid.uuid4()
    c.execute("INSERT INTO events (event_id, incident_id, ts, node_id, camera_id, use_case, class, severity, extra, "
              "rule, published, received) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, '{}', 'Rule X', %s, "
              "now() - make_interval(secs => %s))",
              (eid, incident, ts, node, camera, use_case, cls, severity, published, ago_s))
    if photo_expected:  # a column added later: set apart, so the other tests also run on the old schema
        c.execute("UPDATE events SET photo_expected = true WHERE event_id = %s", (eid,))
    return eid


def closes(c, incident):
    return c.execute("SELECT extra, published, rule, camera_id FROM events WHERE incident_id = %s "
                     "AND class = 'incident_closed'", (incident,)).fetchall()


def fresh(c):
    c.execute("DROP TABLE IF EXISTS events, nodes")
    c.execute(SCHEMA)


def test_restart_helpers():
    assert background.restarted({"uptime_s": 900}, {"uptime_s": 30})
    assert not background.restarted({"uptime_s": 900}, {"uptime_s": 930})
    assert not background.restarted({}, {"uptime_s": 30}), "no earlier report: not a restart"
    started = background.node_started({"time": "2026-11-19T15:30:00+05:30", "uptime_s": 60})
    assert started == datetime(2026, 11, 19, 9, 59, tzinfo=timezone.utc)  # 15:30 +05:30 = 10:00 UTC, minus 60 s
    assert background.node_started({"time": "garbage", "uptime_s": 1}) is None
    print("ok  restart = uptime went down; start time = report time - uptime")


def test_health_time():
    tz = background.SITE_TZ
    try:
        background.SITE_TZ = background.ZoneInfo("Asia/Dubai")
        m = background.health_message({"node_id": "n1", "report": {"time": "2026-11-23T15:30:00+05:30", "fps": 5}})
        assert m["time"] == "2026-11-23T14:00:00+04:00" and m["fps"] == 5, m  # the jetson's IST, in site time
        for odd in (None, "garbage"):
            assert background.health_message({"node_id": "n1", "report": {"time": odd}})["time"] == odd, odd
    finally:
        background.SITE_TZ = tz
    print("ok  vision.health time is in site time, like the alerts; a missing or odd time is passed on as it is")


def test_node_restart(c):
    fresh(c)
    restart = T0 + timedelta(minutes=10)
    add(c, "A open before", "motion_start", "warning", T0)
    add(c, "B ended", "crowd_start", "warning", T0, use_case="crowd")
    add(c, "B ended", "crowd_end", "info", T0 + timedelta(minutes=1), use_case="crowd")
    add(c, "C opened after restart", "motion_start", "warning", restart + timedelta(seconds=5), camera="cam2")
    add(c, "D other node", "motion_start", "warning", T0, node="n2")
    add(c, "E hub's own", "node_down", "critical", T0, camera="node", use_case="health")
    add(c, "E hub's own", "failover", "warning", T0, camera="node", use_case="health")
    add(c, "E2 hub's disk", "disk_low", "warning", T0, node="hub", camera="hub", use_case="health")
    add(c, "H vlm down", "vlm_down", "warning", T0, camera="node", use_case="health")      # the node's own warnings,
    add(c, "I settings refused", "settings_rejected", "warning", T0, camera="node", use_case="settings")  # on camera
    add(c, "J engine missing", "engine_missing", "warning", T0, camera="node", use_case="pipeline")      # "node" too
    add(c, "F info only", "pose_stats", "info", T0)
    add(c, "G camera offline", "camera_offline", "warning", T0, use_case="health")
    n = background.close_open(c, "node_restart", restart, node_id="n1", node_started=restart.isoformat())
    assert n == 5, n
    for inc in ("A open before", "G camera offline", "H vlm down", "I settings refused", "J engine missing"):
        (r,) = closes(c, inc)
        assert r["extra"]["why"] == "node_restart" and r["published"] is False and r["rule"] == "Rule X", r
    for inc in ("B ended", "C opened after restart", "D other node", "E hub's own", "E2 hub's disk",
                "F info only"):
        assert closes(c, inc) == [], inc
    assert background.close_open(c, "node_restart", restart, node_id="n1") == 0, "closing twice does nothing"
    print("ok  node restart: what was open before it is closed (sent to Kafka); ended, newer, other nodes', "
          "the hub's own and info-only are left alone; repeat-safe; the node's own warnings (vlm_down, settings, "
          "engine) close too")


def test_camera_reset(c):
    fresh(c)
    add(c, "P crowd cam1", "crowd_start", "warning", T0, use_case="crowd")
    add(c, "Q crowd cam2", "crowd_start", "warning", T0, camera="cam2", use_case="crowd")
    add(c, "R motion cam1", "motion_start", "warning", T0)
    n = background.close_open(c, "schedule_paused", T0 + timedelta(minutes=1), node_id="n1", camera_id="cam1",
                              use_case="crowd")
    assert n == 1 and closes(c, "P crowd cam1") and not closes(c, "Q crowd cam2") and not closes(c, "R motion cam1")
    print("ok  schedule pause / plugin reset: only that camera's use case is closed")


def test_quiet_cleanup(c):
    fresh(c)
    add(c, "old", "no_vest", "warning", T0, use_case="ppe")
    assert background.close_open(c, "cleanup", T0 + timedelta(hours=2), publish=False) == 1
    (r,) = closes(c, "old")
    assert r["published"] is True, "quiet: marked as sent, so the publisher never sends it"
    print("ok  backlog cleanup closes quietly (nothing for Kafka)")


def test_review(c):
    fresh(c)
    add(c, "H height", "at_height_unverified", "critical", T0, use_case="worker_at_height")
    assert background.close_incident(c, "nope", "Asha") is None
    assert background.close_incident(c, "H height", "Asha", "checked the footage, harness on") == "closed"
    assert background.close_incident(c, "H height", "Asha") == "already_closed"
    (r,) = closes(c, "H height")
    assert r["extra"] == {"why": "reviewed", "by": "Asha", "note": "checked the footage, harness on"}, r
    assert r["published"] is False and r["camera_id"] == "cam1"
    print("ok  review: closed once with who and why, sent to Kafka; unknown -> None, twice -> already_closed")


def test_publisher_sends_closes(c):
    for end in ("incident_closed", "camera_slow_end"):
        assert end in background.ENDS, f"{end}: the publisher only sends info events that are ends"
    print("ok  incident_closed and camera_slow_end are ends: shown as closed and sent to Kafka")


def test_publisher_waits_for_photo(c):
    fresh(c)
    def ready():
        return [(r["incident_id"], r["class"]) for r in background.ready(c)]
    w = add(c, "W photo coming", "no_vest", "warning", T0, published=False, ago_s=1, photo_expected=True)
    add(c, "W photo coming", "no_vest_end", "info", T0, published=False)  # its end, right behind it
    x = add(c, "X photo here", "no_vest", "warning", T0, published=False, ago_s=1, photo_expected=True)
    c.execute("UPDATE events SET has_evidence = true WHERE event_id = %s", (x,))
    add(c, "Y photo lost", "no_vest", "warning", T0, published=False, ago_s=background.PHOTO_WAIT_S + 1,
        photo_expected=True)
    add(c, "Z no photo", "camera_offline", "warning", T0, published=False, ago_s=2)
    got = ready()
    assert sorted(got) == [("X photo here", "no_vest"), ("Y photo lost", "no_vest"), ("Z no photo", "camera_offline")], got
    c.execute("UPDATE events SET has_evidence = true WHERE event_id = %s", (w,))  # the photo arrives
    got = ready()
    assert got.index(("W photo coming", "no_vest")) < got.index(("W photo coming", "no_vest_end")), got
    print(f"ok  publisher: an alert whose photo is on its way waits for it (at most {background.PHOTO_WAIT_S:g} s) and "
          "its end waits behind it; with the photo, without one expected, or after the wait it goes")


if __name__ == "__main__":
    test_restart_helpers()
    test_health_time()
    with psycopg.connect(URL, row_factory=dict_row, autocommit=True) as conn:
        for t in (test_node_restart, test_camera_reset, test_quiet_cleanup, test_review, test_publisher_sends_closes,
                  test_publisher_waits_for_photo):
            t(conn)
        conn.execute("DROP TABLE IF EXISTS events, nodes")
    print("PASS: incidents whose end can no longer come are closed: node restart, camera reset, review, cleanup")
