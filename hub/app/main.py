"""api-dashboard: the hub's API.
From the nodes: POST /api/v1/events (a list; an event_id already stored is ignored), POST /api/v1/evidence/{event_id}
(a JPEG), POST /api/v1/nodes/{node_id}/health, GET /api/v1/nodes/{node_id}/config (configs/<node_id>.yaml: later
built from CampNeuron's rules). Alerts go on to Kafka in CampNeuron's format (background.py).
Dashboard API: incidents grouped by incident_id; nodes and their status. /health checks the database.
No sign-in yet (camp network only)."""
import json
import os
import re
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from . import background, failover
from .version import COMMIT, VERSION

DB_URL = os.environ.get("DATABASE_URL", "postgresql://vision:change-me@localhost:5432/vision")
EVIDENCE = Path(os.environ.get("EVIDENCE_DIR", "/data/evidence"))
CONFIGS = Path(os.environ.get("CONFIG_DIR", "/data/configs"))
MAX_JPEG = 5 * 1024 * 1024
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
NODE_ID = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
LEVELS = {0: "info", 1: "warning", 2: "critical"}
RESETS = ("schedule_paused", "plugin_reset")  # a camera's plugin starts fresh: what it had open can never end
SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
  event_id uuid PRIMARY KEY, incident_id text NOT NULL, ts timestamptz NOT NULL, site_id text, node_id text,
  camera_id text NOT NULL, use_case text NOT NULL, class text NOT NULL, severity text NOT NULL,
  confidence real, track_id bigint, has_evidence boolean NOT NULL DEFAULT false, extra jsonb,
  rule text, instance text, model text, published boolean NOT NULL DEFAULT false,
  received timestamptz NOT NULL DEFAULT now());
ALTER TABLE events ADD COLUMN IF NOT EXISTS photo_expected boolean NOT NULL DEFAULT false;
CREATE INDEX IF NOT EXISTS events_incident ON events (incident_id);
CREATE INDEX IF NOT EXISTS events_ts ON events (ts DESC);
CREATE INDEX IF NOT EXISTS events_unpublished ON events (received) WHERE NOT published;
CREATE TABLE IF NOT EXISTS nodes (node_id text PRIMARY KEY, site_id text, last_seen timestamptz NOT NULL,
  down_since timestamptz, report jsonb);
"""
pool = ConnectionPool(DB_URL, min_size=1, max_size=8, open=False, kwargs={"row_factory": dict_row})


@asynccontextmanager
async def lifespan(app):
    print(f"hub version {VERSION} ({COMMIT}): starting", flush=True)
    pool.open(wait=True, timeout=60)
    with pool.connection() as c:
        c.execute(SCHEMA)
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    background.start(pool)
    yield
    pool.close()


app = FastAPI(title="api-dashboard", version=VERSION, lifespan=lifespan)


@app.get("/health")
def health():
    try:
        with pool.connection() as c:
            c.execute("SELECT 1")
    except Exception as e:
        raise HTTPException(503, f"database unavailable: {str(e)[:200]}")
    return {"status": "ok", "database": "ok", "version": VERSION, "commit": COMMIT}


async def _json(request: Request):
    return await request.json()


async def _body(request: Request):
    return await request.body()


# Handlers that use the database are plain def: FastAPI runs them on worker threads, so a slow or stuck database
# (or no free connection in the pool) never freezes the event loop and every other request. The body is read by the
# async dependencies above.
@app.post("/api/v1/events")
def receive_events(batch=Depends(_json)):
    if not isinstance(batch, list):
        raise HTTPException(422, "expected a list of events")
    new, rejected = 0, []
    with pool.connection() as c:
        for e in batch:
            try:
                track = e.get("track_id")
                with c.transaction():  # one bad event is rejected on its own; the rest of the batch is kept
                    cur = c.execute(
                        "INSERT INTO events (event_id, incident_id, ts, site_id, node_id, camera_id, use_case, class, "
                        "severity, confidence, track_id, extra, rule, instance, model, photo_expected) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (event_id) DO NOTHING",
                        (e["event_id"], e.get("incident_id") or e["event_id"], e["timestamp"], e.get("site_id"),
                         e.get("node_id"), e["camera_id"], e["use_case"], e["class"], e.get("severity", "info"),
                         e.get("confidence"), track if isinstance(track, int) and 0 <= track < 2 ** 63 else None,
                         json.dumps(e.get("extra", {})), e.get("rule"), e.get("instance"), e.get("model"),
                         bool(e.get("snapshot_ref"))))  # the node sends the photo right after: the publisher waits
                    new += cur.rowcount
                    if cur.rowcount and e["class"] in RESETS and e.get("node_id"):  # the plugin started fresh
                        background.close_open(c, e["class"], datetime.fromisoformat(e["timestamp"]),
                                              node_id=e.get("node_id"), camera_id=e["camera_id"], use_case=e["use_case"])
            except Exception as err:
                rejected.append({"event_id": e.get("event_id") if isinstance(e, dict) else None, "error": str(err)[:120]})
    return {"accepted": len(batch) - len(rejected), "new": new, "rejected": rejected}


@app.post("/api/v1/evidence/{event_id}")
def receive_evidence(event_id: str, data: bytes = Depends(_body)):
    if not UUID.match(event_id):
        raise HTTPException(422, "bad event_id")
    if len(data) > MAX_JPEG or not data.startswith(b"\xff\xd8"):
        raise HTTPException(422, "expected a JPEG under 5 MB")
    (EVIDENCE / f"{event_id}.jpg").write_bytes(data)
    with pool.connection() as c:
        c.execute("UPDATE events SET has_evidence = true WHERE event_id = %s", (event_id,))
    return {"ok": True}


@app.get("/api/v1/evidence/{event_id}")
def get_evidence(event_id: str):
    path = EVIDENCE / f"{event_id}.jpg"
    if not UUID.match(event_id) or not path.exists():
        raise HTTPException(404, "no evidence for this event")
    return FileResponse(path, media_type="image/jpeg")


@app.post("/api/v1/nodes/{node_id}/health")
def receive_health(node_id: str, report=Depends(_json)):
    if not NODE_ID.match(node_id):
        raise HTTPException(422, "bad node_id")
    if not isinstance(report, dict):
        raise HTTPException(422, "expected a health report object")
    with pool.connection() as c:
        before = c.execute("SELECT down_since, report FROM nodes WHERE node_id = %s", (node_id,)).fetchone()
        c.execute("INSERT INTO nodes (node_id, site_id, last_seen, report) VALUES (%s, %s, now(), %s) "
                  "ON CONFLICT (node_id) DO UPDATE SET site_id = EXCLUDED.site_id, last_seen = now(), "
                  "report = EXCLUDED.report, down_since = NULL", (node_id, report.get("site_id"), json.dumps(report)))
        if before and before["down_since"]:  # it was down: close the incident
            background.node_event(c, node_id, report.get("site_id"), "node_up", "info", before["down_since"],
                                  {"down_since": before["down_since"].isoformat()})
        started = background.node_started(report)
        if before and started and background.restarted(before["report"] or {}, report):
            # its plugins forgot what was open: close what began before the restart (still true = raised again)
            n = background.close_open(c, "node_restart", started, node_id=node_id, node_started=started.isoformat())
            print(f"node {node_id}: restarted at {started:%H:%M:%S}, {n} open incidents closed", flush=True)
    return {"ok": True}


@app.get("/api/v1/nodes/{node_id}/config", response_class=PlainTextResponse)
def node_config(node_id: str):
    path = CONFIGS / f"{node_id}.yaml"
    if not NODE_ID.match(node_id) or not path.exists():
        raise HTTPException(404, "no settings for this node")
    with pool.connection() as c:  # nodes that are down right now: their spare also gets their cameras
        down = {r["node_id"] for r in c.execute("SELECT node_id FROM nodes WHERE down_since IS NOT NULL").fetchall()}
    text, cover = failover.settings_for(node_id, CONFIGS, down)
    return PlainTextResponse(text, media_type="text/yaml")


@app.get("/api/v1/nodes")
def list_nodes():
    with pool.connection() as c:
        rows = c.execute("SELECT node_id, site_id, last_seen, down_since FROM nodes ORDER BY node_id").fetchall()
    return [dict(r, status="down" if r["down_since"] else "up") for r in rows]


@app.get("/api/v1/incidents")
def incidents(status: str = "open", hours: int = 24, limit: int = 100):
    """Incidents grouped by incident_id, worst and most recent first. status: open | closed | all."""
    level = "max(CASE severity WHEN 'critical' THEN 2 WHEN 'warning' THEN 1 ELSE 0 END)"
    closed = "bool_or(class = ANY(%(ends)s))"
    having = {"open": f"NOT {closed}", "closed": closed}.get(status, "true")
    with pool.connection() as c:
        rows = c.execute(f"""
            SELECT incident_id, min(ts) AS started, max(ts) AS latest, min(camera_id) AS camera_id,
                   min(use_case) AS use_case, min(rule) AS rule, min(instance) AS instance,
                   (array_agg(class ORDER BY ts DESC))[1] AS latest_class, {level} AS level, count(*) AS events,
                   {closed} AS closed,
                   (array_agg(event_id::text ORDER BY ts DESC) FILTER (WHERE has_evidence))[1] AS evidence_event
            FROM events WHERE ts > now() - make_interval(hours => %(hours)s)
            GROUP BY incident_id HAVING {level} >= 1 AND {having}
            ORDER BY {closed}, {level} DESC, max(ts) DESC LIMIT %(limit)s""",
                         {"ends": background.ENDS, "hours": hours, "limit": limit}).fetchall()
    for r in rows:
        r["level"] = LEVELS[r["level"]]
        r["evidence_url"] = f"/api/v1/evidence/{r['evidence_event']}" if r["evidence_event"] else None
    return rows


@app.get("/api/v1/incidents/{incident_id}")
def incident(incident_id: str):
    with pool.connection() as c:
        rows = c.execute("SELECT event_id::text, ts, class, severity, confidence, track_id, has_evidence, extra "
                         "FROM events WHERE incident_id = %s ORDER BY ts", (incident_id,)).fetchall()
    if not rows:
        raise HTTPException(404, "no such incident")
    return {"incident_id": incident_id, "events": rows}


@app.post("/api/v1/incidents/{incident_id}/close")
def close_incident(incident_id: str, body=Depends(_json)):
    """An operator closes an incident after review. Body: {"by": "name", "note": "optional"}."""
    by = body.get("by") if isinstance(body, dict) else None
    note = body.get("note", "") if isinstance(body, dict) else ""
    if not isinstance(by, str) or not 0 < len(by.strip()) <= 64 or not isinstance(note, str) or len(note) > 500:
        raise HTTPException(422, "expected {\"by\": name (1-64 characters), \"note\": up to 500 characters}")
    with pool.connection() as c:
        result = background.close_incident(c, incident_id, by.strip(), note)
    if result is None:
        raise HTTPException(404, "no such incident")
    return {"incident_id": incident_id, "result": result}


@app.get("/", response_class=HTMLResponse)
def page():
    return """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Open incidents</title><style>
:root{color-scheme:light dark;font-family:system-ui,sans-serif}body{margin:1.5rem}h1{font-size:1.4rem}
table{border-collapse:collapse;width:100%}td,th{padding:.4rem .6rem;border-bottom:1px solid #8884;text-align:left;vertical-align:top}
.critical{color:#c62828;font-weight:600}.warning{color:#b26a00;font-weight:600}img{max-width:240px;border-radius:4px}
</style></head><body><h1>Open incidents <small id="n"></small></h1>
<table><thead><tr><th>Level</th><th>Rule</th><th>Where</th><th>Camera</th><th>Latest</th><th>Since</th><th>Events</th><th>Snapshot</th><th></th></tr></thead>
<tbody id="rows"></tbody></table><script>
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function load(){const r=await fetch('/api/v1/incidents?status=open');const d=await r.json();
document.getElementById('n').textContent='('+d.length+')';
document.getElementById('rows').innerHTML=d.map(i=>`<tr><td class="${esc(i.level)}">${esc(i.level)}</td><td>${esc(i.rule||i.use_case)}</td>
<td>${esc(i.instance)}</td><td>${esc(i.camera_id)}</td><td>${esc(i.latest_class)}</td><td>${new Date(i.started).toLocaleTimeString()}</td>
<td>${i.events}</td><td>${i.evidence_url?`<img src="${esc(i.evidence_url)}">`:''}</td>
<td><button data-id="${esc(i.incident_id)}">Close</button></td></tr>`).join('');}
document.getElementById('rows').addEventListener('click',async e=>{const id=e.target.dataset&&e.target.dataset.id;if(!id)return;
let by='';try{by=localStorage.getItem('closer')||''}catch(_){}
by=prompt('Reviewed by (your name):',by);if(!by)return;try{localStorage.setItem('closer',by)}catch(_){}
const note=prompt('Note (optional):','')||'';
const r=await fetch('/api/v1/incidents/'+encodeURIComponent(id)+'/close',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({by,note})});
if(!r.ok)alert('Could not close: '+r.status);load();});
load();setInterval(load,5000);</script></body></html>"""


# ---- Demo page: which node watches the demo camera, live (GET /demo) ----
DEMO_CAMERA = os.environ.get("DEMO_CAMERA", "realcam")


@app.get("/api/v1/demo/status")
def demo_status(camera: str = DEMO_CAMERA):
    """Nodes (up/down, cameras from their last health report) and the demo camera's latest alerts."""
    if not NODE_ID.match(camera):
        raise HTTPException(400, "bad camera id")
    with pool.connection() as c:
        nodes = c.execute(
            "SELECT node_id, last_seen, down_since, report->'cameras_fps' AS cameras, "
            "report->>'version' AS version, report->>'gpu_load_pct' AS gpu FROM nodes ORDER BY node_id").fetchall()
        alerts = c.execute(
            "SELECT event_id, ts, node_id, class, severity, has_evidence FROM events "
            "WHERE camera_id = %s AND ts > now() - interval '1 hour' ORDER BY ts DESC LIMIT 8", (camera,)).fetchall()
    out = [dict(n, cameras=n["cameras"] or {}, status="down" if n["down_since"] else "up") for n in nodes]
    return {"camera": camera,
            "watched_by": [n["node_id"] for n in out if n["status"] == "up" and camera in n["cameras"]],
            "nodes": out,
            "alerts": [dict(a, event_id=str(a["event_id"]),
                            photo=f"/api/v1/evidence/{a['event_id']}" if a["has_evidence"] else None) for a in alerts]}


@app.get("/demo", response_class=HTMLResponse)
def demo_page():
    return """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Live failover</title><style>
:root{color-scheme:light dark;font-family:system-ui,sans-serif}body{margin:1.5rem;max-width:1100px}
h1{font-size:1.4rem;margin:0 0 1rem}#banner{padding:1rem 1.2rem;border-radius:10px;font-size:1.4rem;font-weight:700;margin-bottom:1rem}
.ok{background:#1b5e2026;color:#2e7d32}.bad{background:#c6282826;color:#c62828}
#nodes{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:1rem;margin-bottom:1.5rem}
.node{border:2px solid #8884;border-radius:10px;padding:1rem}.node.up{border-color:#2e7d32}.node.down{border-color:#c62828;opacity:.75}
.node h2{margin:0 0 .4rem;font-size:1.2rem;display:flex;justify-content:space-between}.st{font-size:1rem}
.up .st{color:#2e7d32}.down .st{color:#c62828}.meta{font-size:.85rem;opacity:.75;margin-bottom:.5rem}
.cam{display:inline-block;padding:.15rem .45rem;margin:.15rem;border-radius:6px;background:#8882;font-size:.85rem}
.cam.demo{background:#1565c0;color:#fff;font-weight:700}
table{border-collapse:collapse;width:100%}td,th{padding:.4rem .6rem;border-bottom:1px solid #8884;text-align:left;vertical-align:middle}
img{max-width:220px;border-radius:6px}.critical{color:#c62828;font-weight:600}.warning{color:#b26a00;font-weight:600}
#err{color:#c62828}</style></head><body>
<h1>Live failover <small id="upd"></small> <span id="err"></span></h1>
<div id="banner">Loading…</div><div id="nodes"></div>
<h2 style="font-size:1.1rem">Latest alerts from <span id="cam"></span></h2>
<table><thead><tr><th>Time</th><th>From</th><th>Alert</th><th>Photo</th></tr></thead><tbody id="rows"></tbody></table>
<script>
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const ago=t=>{const s=Math.round((Date.now()-new Date(t))/1000);return s<90?s+' s ago':Math.round(s/60)+' min ago'};
async function load(){try{const d=await (await fetch('/api/v1/demo/status')).json();
document.getElementById('err').textContent='';document.getElementById('upd').textContent='updated '+new Date().toLocaleTimeString();
document.getElementById('cam').textContent=d.camera;const b=document.getElementById('banner');
b.className=d.watched_by.length?'ok':'bad';
b.textContent=d.watched_by.length?`${d.camera} is watched by ${d.watched_by.join(' + ')}`:`${d.camera} is NOT watched by any node`;
document.getElementById('nodes').innerHTML=d.nodes.map(n=>`<div class="node ${n.status}"><h2>${esc(n.node_id)}<span class="st">${n.status.toUpperCase()}</span></h2>
<div class="meta">last report ${esc(ago(n.last_seen))}${n.down_since?' · down since '+new Date(n.down_since).toLocaleTimeString():''}${n.gpu?' · GPU '+esc(n.gpu)+'%':''}${n.version?' · v'+esc(n.version):''}</div>
<div>${Object.keys(n.cameras).sort().map(c=>`<span class="cam ${c===d.camera?'demo':''}">${esc(c)}</span>`).join('')||'<i>no cameras</i>'}</div>
<div class="meta" style="margin-top:.4rem">${Object.keys(n.cameras).length} cameras</div></div>`).join('');
document.getElementById('rows').innerHTML=d.alerts.map(a=>`<tr><td>${new Date(a.ts).toLocaleTimeString()}</td><td><b>${esc(a.node_id)}</b></td>
<td class="${esc(a.severity)}">${esc(a.class)}</td><td>${a.photo?`<img src="${esc(a.photo)}" loading="lazy">`:''}</td></tr>`).join('')||'<tr><td colspan="4"><i>No alerts in the last hour</i></td></tr>';
}catch(e){document.getElementById('err').textContent='hub not answering'}}
load();setInterval(load,3000);</script></body></html>"""
