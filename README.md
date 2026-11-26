# Vision_AI_Pipeline

AI safety monitoring for camps: CCTV cameras → Jetson edge nodes (detect) → hub (collect) → Kafka → CampNeuron.
How it runs today, what was measured and what is next: [HANDOFF.md](HANDOFF.md). Progress: [ROADMAP.txt](ROADMAP.txt).

## Layout

```
vp/             the node (Python, DeepStream): main loop, pipeline, outbox, health, heartbeat
  plugins/      one file per use case (ppe, man_down, spill, ...)
config/         DeepStream model configs + labels (in the image); bootstrap.yaml and node.yaml for a bare node (not in the image)
parsers/        C++ output parsers for DeepStream (compiled on the jetson: tools/install_node.sh)
tests/          node tests, one file each, no GPU or cameras needed: tools/run_tests.sh (also run in the image's test stage; not shipped)
docker/         the node's image (Dockerfile.jetson), compose file, .env (VERSION, TRT)
hub/            the hub: FastAPI + Postgres + Kafka (own compose, own tests); configs/ = each node's settings
tools/          setting up and running nodes: install_node.sh, release.sh, run_tests.sh, check_daily.sh, hub_backup.sh, services
  bench/        the pilot's test bench: fake cameras, stand-in VLM, stress, soak, network/disk drills, memory logs
  lab/          one-off experiments and tuning: record + replay poses, tracker compare, smart-record probe
docs/           exit codes, K8s test plan, Kafka contract changes
recordings/     pose recordings for tools/lab/replay.py
```

Not in git, on each jetson: `/var/lib/vision/` (data, models + engines per TensorRT version, bootstrap.yaml).
Test videos on the pilot: `~/Videos/vision-pipeline/`.

## Kubernetes: the six answers

Every K3s setting follows from these (handbook, Kubernetes 9). Decided 26 Nov, before any manifest.

| Question | Node (`vp/`, one per jetson) | Hub (api-dashboard + Postgres) |
|---|---|---|
| 1. Can two copies run at once? | **No.** Both would read the same cameras, send every alert twice and share one outbox. → `Recreate`, 1 replica | **No.** Its background jobs (node monitor, retention, Kafka publisher) would run twice. → `Recreate`, 1 replica each |
| 2. Must it run on a specific machine? | **Yes.** Its cameras, its engines (built for that GPU and TensorRT) and its outbox are on that jetson. → `nodeSelector` on the hostname, one Deployment per jetson. Failover is the hub's job (node_down → another jetson takes the cameras), never K3s moving the pod | **Yes**, for Postgres: its data is on one disk. → `nodeSelector` on the hub machine |
| 3. What does it write, and must it survive? | `/app/data` (outbox, photos, settings copies): **must survive** → `hostPath` `/var/lib/vision/data`, `type: Directory` (fails if missing instead of creating an empty one). Engines: `hostPath` `/var/lib/vision/models/trt-<TRT>`, read-only. Heartbeat: `emptyDir` `medium: Memory` on `/dev/shm` (also replaces `shm_size: 1gb`) | Postgres data: **must survive** → `hostPath` (or local PV), plus a nightly backup kept off the machine. Evidence photos: must survive → `hostPath`. Kafka: test only (CampNeuron's Kafka later) |
| 4. What settings and secrets does it need? | `bootstrap.yaml` (who this jetson is) → ConfigMap per jetson. All other settings come from the hub over HTTP, not from K3s. Secrets: none yet (hub auth/TLS later → Secret) | Node settings (`hub/configs/*.yaml`) → ConfigMap (until CampNeuron sends them). `POSTGRES_PASSWORD` → Secret, never in Git |
| 5. Does it receive requests? | **No**: it only sends (hub, VLM, cameras are pulled). → no Service. `hostNetwork: true` as today, so cameras and hub are reached exactly as from the host | **Yes**: nodes post events and health to :8100. → Service (NodePort 8100, or hostNetwork), readiness on `/health`. Postgres: internal Service only |
| 6. How do we know it's alive; how long to start? | Liveness: `python3 -m vp.heartbeat` (heartbeat under 60 s old), every 30 s, 3 failures. Start-up: engines load in ~1–3 min → startup probe with the same command, up to 10 min. Exit 3 (new settings) counts as a crash in K3s: apply settings without exiting first (docs/exit_codes.md) | Liveness and readiness: `GET /health` (checks the database), start-up ~60 s |

Also needed for the node: the NVIDIA runtime class (GPU), a stop grace of 60 s (`terminationGracePeriodSeconds`), resource requests, and an SSD first (K3s keeps its own copy of the 5.4 GB image and starts deleting images above ~85% disk; the pilot is at 81%).

## Releasing node code

Raise `VERSION` in `docker/.env`, commit, then `tools/release.sh --deploy`. It refuses uncommitted code, a version
already released and any failing test (host, then inside the image's test stage); it tags the commit `node-v<VERSION>`.
Rollback: set the previous `VERSION` in `docker/.env` and `docker compose -f docker/compose.node.yaml up -d`.

## Quick start

```bash
tools/run_tests.sh                                            # node tests (~1 min)
(cd hub && docker compose up -d)                              # hub first
GIT_COMMIT=$(git describe --always --dirty) docker compose -f docker/compose.node.yaml up -d --build
tools/install_node.sh --check --container                     # what a new jetson still needs
```
