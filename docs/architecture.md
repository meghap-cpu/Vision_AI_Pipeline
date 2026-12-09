# Architecture

How the system is built and why. For setting it up and testing it, follow the [README](../README.md).

## The parts

```mermaid
flowchart LR
  cams(("CCTV cameras"))

  subgraph edge["Edge Jetsons × N"]
    pipeline["Vision pipeline<br/>node/"]
  end

  subgraph vlms["VLM Jetsons"]
    vlm1["Main VLM<br/>vLLM, Qwen3-VL-4B"]
    vlm2["Backup VLM"]
  end

  subgraph central["Central Jetson: hub/"]
    cfg["Node settings<br/>configs/*.yaml"]
    fo["Node failover<br/>app/failover.py"]
    api["Hub API, port 8100<br/>app/main.py"]
    db[("Postgres")]
    bg["Background jobs<br/>app/background.py"]
  end

  kafka["CampNeuron's Kafka<br/>safety.alerts, vision.health"]
  cn["CampNeuron"]
  op(("Operator"))

  cams -->|"RTSP video"| pipeline
  pipeline -->|"photos: fire? harness?"| vlm1
  pipeline -.->|"when the main one fails"| vlm2
  pipeline -->|"alerts, photos, health"| api
  cfg --> fo
  fo -->|"own cameras + a down partner's"| api
  api -->|"settings: the node asks every 60 s"| pipeline
  api --> db
  bg <-->|"new alerts; node_down when health stops"| db
  bg -->|"alerts in CampNeuron's format"| kafka
  kafka --> cn
  op -->|"views and closes incidents"| api
```

| Part | Runs where | What it does | In this repo |
| --- | --- | --- | --- |
| **Vision pipeline** (a **node**) | One per edge Jetson, up to 16 cameras each | Reads the cameras, runs the AI models, applies the safety rules, sends alerts with photos | `node/` |
| **Hub** | The central Jetson | Receives alerts, photos and health reports; groups alerts into incidents; serves each node its settings; spots dead nodes; hands alerts to Kafka | `hub/` |
| **Postgres** | The central Jetson, next to the hub | Keeps alerts, incidents and node status | `hub/compose.yaml` |
| **Kafka** | CampNeuron's, in production. The hub's own only for testing | Carries alerts and health to CampNeuron | `hub/compose.yaml` (test only) |
| **VLM** | 2 to 4 separate Jetsons, one main and one backup per node | Answers questions about a photo, for fire and smoke and for worker at height | Not in the repo. The stand-in for testing is `tools/bench/standin_vlm.py` |

The edge Jetsons only **send**: nothing connects to them. This keeps them simple to secure and lets them work
behind any network.

## Inside a node

One node is one Python process (`node/main.py`) plus one worker process per use case.

```mermaid
flowchart TD
  cams(("Cameras")) -->|"RTSP"| pipe["DeepStream pipeline: video/pipeline.py<br/>person detector, tracker, PPE, pose, spill"]
  pipe --> probe["Probe on the video thread: main.py<br/>video/pose.py, video/pixels.py"]
  probe --> router["Router: video/router.py"]
  router -->|"frames at analysis_fps"| worker["One worker process per use case<br/>worker.py, settings/schedule.py"]
  worker --> plugins["Plugins: plugins/*.py<br/>built on plugins/base.py"]
  plugins -->|"fire_smoke, worker_at_height"| vlmc["VLM client: vlm.py"]
  vlmc --> vlms["VLM Jetsons"]
  plugins -->|"events"| loop["Main loop: main.py"]
  loop --> outbox[("Outbox, SQLite<br/>delivery/outbox.py")]
  loop -->|"photo wanted"| snaps["Snapshots: video/snapshots.py"]
  snaps -->|"photo file"| outbox
  outbox --> up["Uploader: delivery/uploader.py"]
  up -->|"events, then photos"| hub["Hub"]
  ret["Retention: delivery/retention.py"] -.->|"deletes only what was delivered"| outbox
  hub -->|"settings"| rc["Settings: settings/remote_config.py,<br/>settings.py, rules.py"]
  rc -->|"at start; new ones: exit 3 and restart"| loop
  mon["Monitoring: monitoring/<br/>health, heartbeat, watchdog, vlm_watch, version"] -->|"health report every 30 s"| hub
  mon -->|"camera_offline, vlm_down, ..."| outbox
```

1. **Video.** DeepStream decodes every camera on the GPU, batches the frames, and runs the person detector and
   tracker on all of them. Extra models (PPE, pose, spill) run only on the cameras that need them.
2. **Probe.** A function on DeepStream's video thread turns each frame's detections into a plain `Frame` of
   `Obj`s (`node/plugins/base.py`). It must be fast and must never raise, so every probe goes through
   `ErrorCounter` (`node/monitoring/supervisor.py`).
3. **Router.** It decides which use cases get each camera's frame, at that camera's `analysis_fps` (5 by
   default, of the camera's 25 to 30). It also decides which use cases need pixels right now: a small gray crop
   for motion, or a colour crop for the VLM.
4. **Workers.** Each use case runs in its own process, so a crash or a slow VLM answer in one rule never stops
   the others. A crashed worker restarts at once, then after 5, 10, 20, 40 and 60 seconds (`RestartPolicy`).
5. **Plugins.** One plugin instance per camera keeps that camera's state between frames (who has been without a
   helmet for how long). `on_frame(frame)` returns a list of events, usually empty.
6. **Outbox.** Every event is written to a local SQLite file before anything else. It survives restarts, crashes
   and a hub that is down for days.
7. **Snapshots.** An alert asks for a photo. The next frame from that camera is drawn on (people, boxes, zones)
   and saved in a background thread. A request older than 5 seconds expires, so an offline camera can never
   attach a photo of a different moment.
8. **Uploader.** It sends events first, then photos on their own. A photo can never hold an alert back.

## Code map: which file calls which

Every arrow below is a real call or import in the code. Solid arrows are function calls inside one process,
dotted arrows are queues between processes, and thick arrows go over the network (HTTP or Kafka). Paths are
relative to `node/` and `hub/app/`.

```mermaid
flowchart LR
  cams(("CCTV cameras"))
  vlmsrv["VLM servers"]
  kafka["Kafka"]
  pg[("Postgres")]
  op(("Operator"))
  probes["Docker / K3s<br/>health check"]

  subgraph core["node/"]
    main["main.py<br/>start-up, probe, main loop"]
    worker["worker.py<br/>one process per use case"]
    vlm["vlm.py<br/>VLM client, main + backup"]
  end

  subgraph settingsg["node/settings/"]
    remote["remote_config.py"]
    settings["settings.py"]
    rules["rules.py"]
    schedule["schedule.py"]
  end

  subgraph video["node/video/"]
    pipeline["pipeline.py"]
    pconf["pipeline_config.py"]
    router["router.py"]
    pose["pose.py"]
    pixels["pixels.py"]
    snaps["snapshots.py"]
  end

  subgraph pluginsg["node/plugins/"]
    registry["__init__.py<br/>REGISTRY"]
    base["base.py<br/>Plugin, Frame, Obj, event"]
    rulep["crowd · housekeeping · man_down<br/>motion · ppe · spill · test_plugin"]
    vlmp["fire_smoke · worker_at_height"]
  end

  subgraph delivery["node/delivery/"]
    outbox[("outbox.py<br/>SQLite")]
    uploader["uploader.py"]
    retention["retention.py"]
  end

  subgraph monitoring["node/monitoring/"]
    health["health.py"]
    version["version.py"]
    heartbeat["heartbeat.py"]
    watchdog["watchdog.py"]
    vlmwatch["vlm_watch.py"]
    supervisor["supervisor.py"]
  end

  subgraph hub["hub/app/"]
    hmain["main.py<br/>FastAPI routes"]
    failover["failover.py"]
    bg["background.py<br/>Kafka publisher, node monitor, retention"]
    fmt["alert_format.py"]
    cfgs["configs/*.yaml"]
  end

  %% settings
  main -->|"load_node(), watch(), mark_good()"| remote
  remote -->|"from_dict(), load()"| settings
  settings -->|"expand()"| rules
  settings -->|"Schedule"| schedule
  settings -->|"REGISTRY: known use cases"| registry
  remote ==>|"GET /api/v1/nodes/{id}/config"| hmain
  hmain -->|"settings_for()"| failover
  failover -->|"reads"| cfgs

  %% video
  cams ==>|"RTSP"| pipeline
  main -->|"build()"| pipeline
  main -->|"missing_engines()"| pconf
  pipeline -->|"_preprocess_config()"| pconf
  main -->|"decode(), pose_box(), tensors()"| pose
  main -->|"crop_zone(), crop_color()"| pixels
  main -->|"Router, SnapshotRequests, CropStore"| router
  main -->|"ErrorCounter, RestartPolicy"| supervisor

  %% plugins
  main -.->|"Frame queue"| worker
  worker -.->|"events queue"| main
  worker -->|"REGISTRY[use_case]"| registry
  worker -->|"Schedule.active()"| schedule
  registry --> rulep
  registry --> vlmp
  worker -->|"on_frame()"| rulep
  worker -->|"on_frame()"| vlmp
  rulep -->|"Plugin, event(), Handover, iou()"| base
  vlmp -->|"Plugin, event(), Handover"| base
  vlmp -->|"shared().ask()"| vlm
  vlm ==>|"POST /v1/chat/completions"| vlmsrv

  %% delivery
  main -->|"add()"| outbox
  main -->|"submit()"| snaps
  snaps -->|"set_snapshot()"| outbox
  uploader -->|"pending(), mark_sent(), pending_photos()"| outbox
  uploader ==>|"POST /api/v1/events, /api/v1/evidence/{id}"| hmain
  retention -->|"delivered_snapshots(), add()"| outbox

  %% monitoring
  main -->|"beat()"| heartbeat
  probes -.->|"python3 -m node.monitoring.heartbeat"| heartbeat
  watchdog -->|"camera_offline, camera_slow"| outbox
  vlmwatch -->|"vlm_down, vlm_up"| outbox
  vlmwatch ==>|"GET /models"| vlmsrv
  health -->|"VERSION, COMMIT"| version
  health ==>|"POST /api/v1/nodes/{id}/health"| hmain

  %% hub
  hmain -->|"start(), close_open(), node_event(), close_incident()"| bg
  hmain <-->|"events, incidents, nodes"| pg
  bg <-->|"unpublished alerts, node status"| pg
  bg -->|"to_safety_alert()"| fmt
  bg -->|"plan()"| failover
  bg ==>|"safety.alerts, vision.health"| kafka
  op ==>|"/, /demo, /api/v1/incidents"| hmain
```

`main.py` also creates `Uploader`, `Retention`, `HealthReporter`, `CameraWatchdog`, `SlowCameras` and `VLMWatch`
at start-up; those arrows are left out to keep the map readable. `hub/app/close_backlog.py` is a one-off clean-up
script that talks to Postgres only.

## What happens to one alert

| Step | Where | What happens |
| --- | --- | --- |
| 1 | Plugin | Returns an event: use case, camera, class (`crowd_start`), severity (`info`, `warning`, `critical`), and an `incident` key |
| 2 | Outbox | Gives it a unique `event_id`. Builds the `incident_id` as `<node>:<camera>:<use case>:<key>`, so every event about the same thing shares it |
| 3 | Uploader | `POST /api/v1/events`. The hub ignores an `event_id` it already has, so resending is always safe |
| 4 | Uploader | `POST /api/v1/evidence/<event_id>` with the JPEG |
| 5 | Hub | Stores the event in Postgres. The dashboard groups events by `incident_id`: the incident's level is its worst severity |
| 6 | Hub, Kafka publisher | Waits up to 3 seconds for the photo, formats the alert in CampNeuron's shape (`hub/app/alert_format.py`), and publishes it to `safety.alerts`. It is marked published only when Kafka confirms (acks=all). While Kafka is down, alerts wait in Postgres |

**Incidents.** Every start has an end: `crowd_start` is followed by `crowd_end` with the same incident. When the
end can no longer come (the node restarted, a schedule paused the rule, a plugin was reset), the hub closes the
incident itself with `incident_closed`. An operator can also close one after review
(`POST /api/v1/incidents/<id>/close`).

## How it heals itself

| Problem | Who notices | What happens |
| --- | --- | --- |
| A plugin raises an error | The worker (`node/worker.py`) | Only that camera's plugin is affected. After 10 errors in a row, it starts fresh (`plugin_reset`) |
| A worker process dies | The main loop | It restarts it with the back-off above |
| The main loop freezes | Heartbeat (`node/monitoring/heartbeat.py`) | No beat for 60 seconds ends the process (exit 1). Docker's health check and K3s's liveness probe read the same heartbeat file |
| A camera stops | Camera watchdog | `camera_offline` after 15 seconds, `camera_online` when it is back |
| A camera runs slow | `SlowCameras` | `camera_slow` / `camera_slow_end`, so a node at its limit is not silent |
| The VLM stops answering | VLM client (`node/vlm.py`) | Retries on the backup VLM at once, and stays there for a while. `vlm_down` / `vlm_up` from `node/monitoring/vlm_watch.py` |
| The hub is down | Uploader | Keeps everything in the outbox and retries, waiting up to 10 seconds between tries |
| Kafka is down | Hub publisher | Keeps alerts in Postgres and retries |
| A whole node is down | Hub node monitor | `node_down` (critical) after 120 seconds without a health report. Its spare node takes over its cameras ([configuration.md](configuration.md#failover)) |
| The disk fills up | Retention (node and hub) | Deletes the oldest photos and records that were **already delivered**. Never deletes anything not yet delivered. `disk_low` warns first |

**Exit codes.** `0` clean stop; `1` something broke (restart after 5 seconds); `3` planned restart, for new
settings or the memory guard (restart at once). `tools/run_node.sh` and systemd act on these codes; Docker and K3s
restart the node whenever it exits (K3s counts every exit as a restart).

## Design rules

- **Never lose an alert.** Write to disk first, then send. Delete only what the hub has confirmed.
- **Never send an alert twice.** Every event has an `event_id`, and every receiver ignores one it has already seen.
- **One broken thing stays one broken thing.** A camera, a plugin, a worker or a VLM failing never stops the rest.
- **Never silent.** Every failure raises an alert, and every alert has a matching "it's fine again".
- **Keep the video thread fast.** Decisions that need no GPU live outside DeepStream (`router.py`,
  `pipeline_config.py`, `supervisor.py`), so they can be tested on any computer.
- **Settings are data, not code.** Thresholds, cameras and rules come from the hub, so changing them needs no
  release ([configuration.md](configuration.md)).
