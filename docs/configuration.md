# Configuration

Every setting in the system, where it lives, and what happens when it changes. How the parts fit together is in
[architecture.md](architecture.md).

## Where each setting lives

| File | Where | What it sets | How a change takes effect |
| --- | --- | --- | --- |
| `bootstrap.yaml` (`/var/lib/vision/` in Docker and K3s, `config/` when run directly) | Each edge Jetson | **Who this node is** (`node_id`) and where its settings come from (`config_url`) | Restart the node |
| `hub/configs/<node>.yaml` | The hub | **Everything the node does**: cameras, rules, models, VLM, storage limits | By itself, within a minute. No release needed |
| `hub/configs/failover.yaml` | The hub | Which node takes over whose cameras when one goes down | Read when a node next asks for its settings |
| `hub/.env` | The hub | Database password, public address, Kafka, time zone, storage limits | `cd hub && docker compose up -d` |
| `config/*.txt`, `config/labels_*.txt` | In the code (and the image) | How DeepStream runs each AI model | A new release |
| `deploy/docker/.env` | In the code | Which image version to build and run (`VERSION`), which TensorRT models folder (`TRT`) | `tools/release.sh` |
| `deploy/k8s/<node>.yaml` | In the code | How K3s runs the node | `kubectl apply` |

The rule of thumb: **what a node watches for** is a setting on the hub; **how it does it** is code.

## bootstrap.yaml: who this node is

```yaml
node_id: pilot-01
config_url: http://192.168.0.117:8100/api/v1/nodes/pilot-01/config
```

It is written by `tools/install_node.sh` (step 8): `config/bootstrap.yaml` for a node run directly, or
`/var/lib/vision/bootstrap.yaml`, which Docker and K3s mount into the container as `/app/config/bootstrap.yaml`. It may also hold a full set of settings, used only as a last resort.

## Node settings: hub/configs/&lt;node&gt;.yaml

The node fetches these from the hub at start-up, and checks for new ones every 60 seconds.
`hub/configs/pilot-01.yaml` is a complete example. The sections:

| Section | What it holds |
| --- | --- |
| `node_id`, `site_id` | Must match the bootstrap. `site_id` goes into every alert |
| `engine` | The person detector's settings file, the tracker, `max_batch` (16 cameras), the frame size (1280×720) |
| `cameras` | One entry per camera: `id`, `uri` (RTSP), `source_fps`, `analysis_fps` (frames looked at per second, 5 by default), and optionally `use_cases` with each plugin's settings |
| `models` | Extra AI models (PPE, pose, spill): settings file, which cameras they run on, how often (`interval`) |
| `vlm` | `url`, `backup_url`, `model`, `timeout_s` |
| `hub` | `url`: where to send alerts and health |
| `retention` | Storage limits on the node: `snapshot_keep_hours`, `snapshot_max_gb`, `outbox_keep_days`, `disk_warn_free_gb`, `max_memory_gb` (the memory guard) |
| `detection_types` | One per kind of check (in CampNeuron's shape): model name and version, `confidence`, `stability` ([N, M]: seen in N of M frames), `min_object_px`, per-camera `calibrations` |
| `rules` | CampNeuron's safety rules: `name`, `detection`, `severity` (High/Medium/Low), `status` (Active/Draft), and `instances`, one per place: `camera`, `instance` (place name), `zones`, `schedule`, `duration_s`, `cooldown_s` |
| `model_versions` | A label per use case, sent with every alert |

**Two ways to turn on a check for a camera.** Both work, and can be mixed:

```yaml
# 1. Directly on the camera (simple; used by the test settings)
cameras:
- id: cam03
  uri: rtsp://127.0.0.1:8554/cam3
  use_cases:
    crowd: {min_people: 3}

# 2. As a CampNeuron rule (how production settings will come)
rules:
- name: Fire and Smoke
  detection: fire_smoke
  severity: High
  status: Active
  instances:
  - camera: cam11
    instance: Kitchen
    schedule: [{from: "06:00", to: "18:00", days: [mon, tue, wed, thu, fri, sat]}]
```

`node/settings/rules.py` turns rules into the same per-camera settings, so the plugins never see the difference.

**Zones** are fractions of the frame (0 to 1), so they survive a change of camera resolution: a box
`[x1, y1, x2, y2]`, or a polygon of 3 or more `[x, y]` points.

**Schedules** are time windows in the node's local time (or a `timezone`, such as `Asia/Dubai`). A window that
crosses midnight (`22:00` to `06:00`) belongs to the day it starts. No schedule means always on. When a window
ends, the plugin's state is cleared and its open incidents are closed (`schedule_paused`).

**Plugin settings.** Each plugin reads its own settings with a default, at the top of its `__init__` in
`node/plugins/<name>.py`. For example, crowd has `min_people` (4) and `eps` (the group radius, 0.234 of the frame
width). That is the place to look for every setting a plugin takes.

### What happens when the settings change

1. The node fetches the new settings and **checks them thoroughly** (`node/settings/settings.py`): zones inside
   the frame, known use cases, valid schedules, a VLM address for the checks that need one, model
   settings files that exist, and more.
2. If they fail the check, they are **never used**. The node keeps running with the old ones and sends one
   `settings_rejected` alert saying why.
3. If they pass, the node saves a local copy and exits with code 3. systemd, Docker or K3s starts it again with the
   new settings (K3s counts it as a restart).
4. Settings that run for 5 minutes become **last known good**. New settings that fail to start 3 times in a row are
   replaced by the last known good ones (`settings_rolled_back`), and ignored until they change again.

If the hub can't be reached at start-up, the node uses its local copy from last time
(`config_cache.yaml` in the node's data folder: `/var/lib/vision/data` in Docker and K3s, `data/` when run directly). If there's none, it uses the bootstrap file.

## Failover

`hub/configs/failover.yaml`:

```yaml
max_cameras: 16                                  # per node: the engines' largest batch
nodes:
  pilot-01: {spare: pilot-02, address: 192.168.0.140}
  pilot-02: {spare: pilot-01, address: 192.168.0.117}
```

While a node is down, its spare is served its own settings **plus** the down node's cameras, the most serious
use cases first, up to `max_cameras`. The spare picks them up as a normal settings change. A warning says which
cameras are not covered. When the node is back, the cameras drop out of the spare's settings again. `address` is
used to rewrite cameras written as `127.0.0.1` to the down node's real address.

## The hub: hub/.env

Copy `hub/.env.example` to `hub/.env`. It is never committed: it holds the database password.

| Setting | Default | What it does |
| --- | --- | --- |
| `POSTGRES_PASSWORD` | *(required)* | The database password. Make one with `openssl rand -hex 16` |
| `HUB_PUBLIC_URL` | *(required)* | The hub's network address. CampNeuron opens photo links with it, so never `localhost` in production |
| `SITE_TZ` | `UTC` | Time zone of the times in alerts sent to CampNeuron |
| `KAFKA_BOOTSTRAP` | the hub's own test Kafka | CampNeuron's Kafka, as `host:port` |
| `KAFKA_TOPIC` | `safety.alerts` | Where alerts go |
| `KAFKA_HEALTH_TOPIC` | `vision.health` | Where each node's latest health goes, every `HEALTH_EVERY_S` (60) seconds |
| `NODE_DOWN_AFTER_S` | `120` | Seconds without a health report before `node_down` |
| `EVIDENCE_KEEP_DAYS` | `30` | Photos of delivered alerts older than this are deleted |
| `EVIDENCE_MAX_GB` | `20` | Above this, the oldest delivered photos are deleted |
| `EVENTS_KEEP_DAYS` | `90` | Delivered alerts older than this are deleted from Postgres |
| `HUB_ID` | `hub` | The hub's own name in its health alerts |
| `HUB_DISK_WARN_GB` | `2` | `disk_low` below this much free disk (0 turns it off) |
| `DEMO_CAMERA` | `realcam` | The camera shown on the `/demo` page |

## The AI models: config/

| File | Model |
| --- | --- |
| `pgie_yolo26.txt` + `labels_coco8.txt` | The person detector (YOLO26s), runs on every camera |
| `pgie_ppe.txt` + `labels_ppe.txt` | PPE: helmet and vest (RF-DETR) |
| `sgie_pose.txt` | Pose: 17 body points per person (RTMPose), for man down |
| `pgie_spill.txt` + `labels_spill.txt` | Spills (YOLO26n) |

Each file names its ONNX model and its engine under `../models/`, which is `/var/lib/vision/models/trt-<TRT>`
on the Jetson. Engines are built for one exact Jetson model and TensorRT version, so a missing engine raises
`engine_missing` instead of DeepStream quietly rebuilding it at start-up. `config/node.yaml` is a full set of test settings for running from the project folder by hand
(`tools/run_node.sh config/node.yaml`).
