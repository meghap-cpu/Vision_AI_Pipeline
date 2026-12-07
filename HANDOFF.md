# Vision platform: handoff (as of 23 Nov 2026)

Read this first. It carries the work from the previous chats. Milestones and to-dos: `ROADMAP.txt` (in the repo; keep it
up to date in the same commit as the work).

## Goal

AI safety monitoring for camps. CCTV cameras → Jetson edge nodes (detect) → hub (collect) → Kafka `safety.alerts` → CampNeuron (incidents, escalation). Settings flow back: CampNeuron rule engine → hub → nodes. Target: **~100 cameras**, ~16 per edge Jetson, alerts within seconds, unattended for days, nothing lost when the network or hub drops. Later: Kubernetes (K3s) across the Jetsons, as its own round after the review.

## Machines

| Jetson | Role now |
|---|---|
| .139 pilot (AGX Orin 64GB) | hub + node `pilot-01` (16 test cameras); everything below runs here |
| .154 (931 GB SSD) | busy with a colleague's GPU work; our hub and `pilot-02` there are stopped (16 Nov). Lesson: the hub needs its own Jetson |
| .119 | real VLM (vLLM Qwen3-VL-4B, :8010): hung, needs a restart at the Jetson |

## Environment (pilot)

- JetPack 6.2.1 · L4T R36.4.7 · CUDA 12.6 · TensorRT 10.3 · DeepStream 7.1 · pyds 1.2.0 · system Python 3.10 (`/usr/bin/python3` with `PYTHONDONTWRITEBYTECODE=1`; not conda)
- Project `~/vision-pipeline` (GitHub `meghap-cpu/Vision_AI_Pipeline`; `data/`, `models/`, logs, `hub/.env` ignored). **Node data and engines live outside the repo since 26 Nov**: `/var/lib/vision/data` (outbox, photos, settings copies), `/var/lib/vision/models/trt-10.3.0.26` (ONNX + engines), `/var/lib/vision/bootstrap.yaml` (who this jetson is). Image `local/vision-pipeline:<VERSION>`, version and TensorRT folder in `docker/.env`. Build with `GIT_COMMIT=$(git describe --always --dirty) docker compose -f docker/compose.node.yaml up -d --build`: every health report then carries `version` and `commit`. New jetson: `tools/install_node.sh --check --container`, then the same without `--check` (+ `--node-id --hub --onnx --start`)
- **Node runs as a container**: `docker/compose.node.yaml` (systemd `vision-node` is disabled; `tools/run_node.sh` for dev). Memory flat in the container (+34 MB/day over 66 h; the bare node grew 0.5–1.6 GB/day)
- **Since 7 Dec, `pilot-01` on jetson3 runs in K3s, not docker compose**: `k8s/pilot-01.yaml` (deployment `pipeline-pilot-01`, namespace `vision`), data in `/var/lib/vision/pilot-01/data`. The old Docker container and jetson3's Docker images are deleted (disk). Going back: see "Going back to Docker" below
- Services that start at boot (test bench only): `vp-test-cameras` (16 RTSP loops of `~/Videos/vision-pipeline/test_clip.mp4` on :8554), `vp-standin-vlm@8001` / `@8002` (stand-in VLM, 1.7 s, always "compliant"), `jetson-clocks`. Unit files: `deploy/systemd/` (test bench), `tools/jetson-clocks.service`
- Power mode **MAXN** since 23 Nov (`nvpmodel -q` = 0; GPU up to 1300 MHz, was MODE_50W at 816 MHz). The mode survives a reboot. Capacity rows are at 50W unless marked MAXN. Back to 50W: `sudo nvpmodel -m 3`. Watch `hottest` on a hot site
- Disk: eMMC 57 GB, **~1.3 GB free on 23 Nov** (node `disk_low` fired at 0.69 GB). Everything of ours is capped: node photos 2 GB (`snapshot_max_gb`), node outbox 2 days, hub photos 3 GB (`EVIDENCE_MAX_GB=3`), hub events 30 days (`EVENTS_KEEP_DAYS=30`, pilot only), Kafka 1 day (`retention.ms` on the topic; deletes whole pieces of up to 1 GB). What ate the space: Ubuntu snap updates keeping old versions (now `refresh.retain=2`, old ones removed) and old images from `--build`. 26 Nov: `~/miniforge3`, `~/vision-pipeline.zip` and old trial models removed, **12 GB free**. NVMe SSD still not fitted
- Times: Jetson host clock is IST (+05:30), the node container's is UTC (+00:00); hub/Kafka times, `vision.health` included, are Dubai (+04:00, `SITE_TZ`)

## Deploy and test

- Node code: `docker compose -f docker/compose.node.yaml up -d --build` (from the project folder; start the hub first). New version: raise `VERSION` in `docker/.env`. A stopped node stays stopped across reboots (`unless-stopped`): it was off 24-26 Nov unnoticed, so check `docker ps` after any manual stop
- Hub code: raise the version in `hub/compose.yaml` (`HUB_VERSION`, both lines), commit, then `tools/release_hub.sh --deploy` (image `local/vision-hub:<version>`, git tag `hub-v<version>`). Back to an old hub: `cd hub && HUB_VERSION=<old> docker compose up -d api-dashboard`. `.env` changes: `docker compose up -d api-dashboard`
- **After every build: `docker image prune -f`** (each build leaves the old ~5 GB image behind)
- Node settings: `hub/configs/pilot-01.yaml`. **Saving it deploys it: the node restarts by itself.** Bad settings are refused with reasons; last known good kept; rollback after 3 failed starts
- All tests: `tools/run_tests.sh` (node, ~40 s, no GPU) or `tools/run_tests.sh --hub` (adds the hub tests on the scratch database `vision_test`, never the live one). Exit 1 on any failure
- Postgres: `sg docker -c "docker compose exec -T postgres psql -U vision -d vision -c \"…\""` from `hub/` (more reliable than the Kafka console consumer)
- Replays without the GPU: `tools/lab/record_poses.py [--ppe]` records boxes/poses from a clip, `tools/lab/replay.py` feeds them to a plugin

### Going back to Docker (pilot-01 on jetson3)

Only if pilot-01 fails in K3s. jetson3 has no Docker image any more, so this downloads 5.4 GB from the program store on jetson2 (~7 min over Wi-Fi). pilot-01's cameras are unwatched from the first command until pilot-02 takes them over (~2.5–4 min: the hub calls pilot-01 down after 90 s, pilot-02 checks every 60 s and restarts), and pilot-02 watches them until the Docker pilot-01 is back. Run on jetson3, one box at a time:

1. Stop pilot-01 in K3s and wait until it is gone (never two copies). The deployment stays, at 0, for going forward again:
   ```bash
   kubectl scale deploy/pipeline-pilot-01 -n vision --replicas=0
   kubectl get pods -n vision -l node=pilot-01        # repeat until it prints "No resources found"
   ```
2. Make room. The download needs at least 15 GB free (guidebook, Lessons). If `df -h /` shows less, remove K3s's copy of the program (no program uses it now; going forward again downloads it back):
   ```bash
   df -h /
   sudo k3s crictl rmi 192.168.0.117:5000/vision-pipeline:0.9.4      # only if under 15 GB free
   ```
3. Download the program into Docker and give it the name compose uses (the second name takes no space):
   ```bash
   docker pull 192.168.0.117:5000/vision-pipeline:0.9.4
   docker tag 192.168.0.117:5000/vision-pipeline:0.9.4 local/vision-pipeline:0.9.4
   ```
4. Move the data back and start the Docker pilot-01 (`/var/lib/vision/bootstrap.yaml` is still there):
   ```bash
   sudo mv /var/lib/vision/pilot-01/data /var/lib/vision/data
   cd ~/vision-pipeline && docker compose -f docker/compose.node.yaml up -d
   ```
5. Check: must show `settings from: hub` and `starting 8 cameras`, and the hub `pilot-01 up` within a minute:
   ```bash
   docker logs --since 2m docker-vision-node-1 | grep -E "settings from|starting"
   curl -s http://192.168.0.117:8100/api/v1/nodes
   ```

Going forward to K3s again: stop the Docker copy (`docker compose -f docker/compose.node.yaml stop`, `docker update --restart=no docker-vision-node-1`), move the data to `/var/lib/vision/pilot-01/data`, then `kubectl scale deploy/pipeline-pilot-01 -n vision --replicas=1`. Never both at once.

## Node (`vp/`)

- `main.py` + `pipeline.py`: nvurisrcbin per camera → nvstreammux → YOLO26s → nvtracker (NvSORT) → PPE model (whole frame, helmet + vest, only on listed cameras, `interval` possible) → RTMPose → probe (never raises into DeepStream; leaky queues count overruns) → `router.py` → one worker process per use case (`worker.py`; bad settings stay with their camera, fresh plugin after 10 errors in a row, `plugin_reset`)
- `settings.py`, `rules.py`, `remote_config.py`: CampNeuron `detection_types` + `rules` → per-camera use cases; settings from the hub, local copy. A rule's severity overrides the plugin's, so **keep "Harness at Height" severity blank**
- Plugins: motion, crowd, housekeeping, ppe, man_down, spill (YOLO26n, cam05/cam06), fire_smoke (VLM), worker_at_height (VLM). Every start has an end (`*_end`); `plugin.py` has the shared `iou` and `Handover`: a new tracker ID where a person was just lost takes over their timers and open incident (ppe/height 3 s, man down 10 s)
- worker_at_height: Low after 5 s in the zone; High when harness, helmet or vest is missing (VLM), or unverified (no answer in 10 s, 3 s near the edge; too small to judge). A High incident stays open for review
- `vlm.py` (8 s timeout, one client per use case, busy refuses instead of queueing, backup VLM address), `vlm_watch.py` (one `vlm_down` / `vlm_up` per VLM server)
- `watchdog.py`: `camera_offline` / `camera_online` (start-up grace, steady video before online) and `camera_slow` / `camera_slow_end` (2 min median under 90% of the camera's fps)
- `outbox.py` (SQLite, nothing lost), `uploader.py` (events first, photos after, never blocking), `snapshots.py`, `retention.py` (`disk_low` / `disk_ok`; never deletes undelivered), `health.py` (every 30 s; one failing value never stops the report), `supervisor.py` (restart backoff), memory guard (exit 3 above 8 GB)

## Hub (`hub/`, docker compose: `api-dashboard` + `postgres` + `kafka`, port 8100)

- Events table: one row per event, grouped by `incident_id`; an incident is closed when it has an event in `ENDS` (`app/background.py`)
- Publisher: warning/critical and ENDS to `safety.alerts` (acks=all, marked sent only when Kafka confirms). An alert whose photo is on its way waits for it, up to `PHOTO_WAIT_S` (3 s); later events of the incident wait behind it. `vision.health`: each Jetson's status once a minute
- Closes what can no longer end, with `incident_closed`: node restart (uptime went down), `schedule_paused` / `plugin_reset`, operator review (`POST /api/v1/incidents/{id}/close`, dashboard Close button). `app/close_backlog.py` closes an old backlog quietly (nothing sent)
- Node monitor: `node_down` (critical) after `NODE_DOWN_AFTER_S` (90 on the pilot, 120 production) / `node_up`. Failover: a spare node covers a down node's cameras, most serious first; the hub alerts what is not covered (tested live 15 Nov)
- Clean-up: photos by age and cap, never unsent ones; hub's own `disk_low`
- Kafka contract for the Java team: https://claude.ai/artifact/LKrkVbiUJXrqgiu3a2WpgH

## Measured capacity (one Jetson, 16 cameras, MODE_50W, 20–23 Nov)

| Load | fps (target 5; cam00 10) | GPU (30 s avg) | Alert delay p50 / p95 | Dropped |
|---|---|---|---|---|
| Normal (PPE model on cam07, cam08) | all at target | 46–63% | 1.4–1.5 / 2.1–2.2 s | 0 |
| PPE model on all 16, every frame | 4.7–5.0 (cam00 ~5) | 80–99% | 2.2 / 3.0 s | 0 |
| PPE model on all 16, every 2nd frame (`interval: 1`) | slid 5.1 → 3.7 in 9 min | 96–99% | 2.45 / 3.45 s | 0 |
| **MAXN** (23 Nov): PPE model on all 16, every frame | **all at target** (4.9–5.1), 0 slow | 71–90% | 1.53 / 2.16 s | 0 |

- All cameras share one pipeline: when the GPU is full they all slow together, not one camera. `interval: 1` saved nothing (worse, not explained; maybe heat). MAXN fixes the full PPE load: all at target, alert delay as at normal load, hottest 71 C flat over 10 min (indoors, 23 Nov; a hot site has less margin)
- GPU % is busy time, not saturation; fps against target is the real measure
- Photos reach the hub ~15 ms after their alert (p99 50 ms, max 0.8 s)
- VLM: only the stand-in; real VLM capacity not measured (rerun `tools/bench/vlm_bench.py` part C with 8/16/32 concurrent when .119 is back). Height unverified per day: mostly too small (~1,400), no answer ~530 (near-edge 3 s limit)
- Node memory ~4.2 GB under stress, flat
- The looping test clip makes far more alerts than a real camp (~3,900/h): size hub storage on real numbers
- Estimate for 100 cameras: ~7 edge Jetsons, 2–4 VLM Jetsons (fire ≈ 25 checks/s; one VLM Jetson measured 6.2/s at 4 concurrent), hub on its own Jetson, a spare. Network ~25–30 Mbit/s

## Production-readiness review (from 16 Nov)

Per module: read fully → list failures → agree fixes → change with tests (new tests fail on the old code) → deploy and check live → commit. Checklist: robust, bounded, scalable, visible, clean and simple, tested.
- Done: modules 1–17 on the node (settings, pipeline, probe, main loop, worker, plugins, VLM, delivery, health, watchdog), then hub and system: orphan incidents closed, tracker ID switches, `.pyc` out of git, slow cameras, test runner, Kafka photo wait; 23 Nov bug list (polygon zone, incident order, node warnings close on restart, rejected events, hub settings, health time); MAXN kept; risks checked: man-down second alarm after a long hide, rule clashes refused, hub handlers off the event loop, spill letterboxed again
- Accepted, not changed (23 Nov): settings rolled back after 3 starts that fail for another reason (visible as `settings_rolled_back`; save again); `vlm_down` only means unreachable, a VLM that answers `/models` but fails questions shows only in health counts (decide with the real VLM); dashboard "open" looks back 24 h (30 days = 1.6 s per refresh; 1 orphan `node_down` from 12 Nov was the only one hidden, closed quietly)
- Left in round 5: check 24 Nov that PPE open incidents stay near 0 and spill alerts stay ~0/day now spill is letterboxed (`tools/check_daily.sh`); spill boxes after letterboxing not yet seen on a real spill

## Open items

- Waiting on others: real VLM (.119), CampNeuron Kafka address and access, Java team's answers on the contract, labelled man-down clips, camp PPE images, camp footage, safety team timings (near-edge 3 s), NVMe SSDs
- Memory growth on the bare node (source unknown; the container is flat)
- Jetson clock ~7 min off at boot until time sync
- Kafka field `missing_s` vs the design's `no_helmet_seconds`
- Never print camera passwords in logs or health reports (before real cameras)
- Gaps vs target picture: helmet/vest classifier on person crops, video clips (30 s buffer), red zone and crack/corrosion models, sending models to the Jetsons, TLS and camera credentials (Java team)

## How we work (keep this)

- Plain, short explanations with a one-line lesson for each finding (the user wants to learn while we work)
- One step at a time: short plan table, then one command block, then "done when" checks. User pastes output
- Read the real code before fixing it; don't guess. Write the test first and run it against the old code to prove it fails
- Warn before saving `hub/configs/pilot-01.yaml` (the node restarts)
- Start watching before starting a test stream. Make fakes as slow as reality (an instant fake VLM hid a bug)
- Long runs write to a log file. Never `rm -rf` a previous run's data. `/tmp` clears on reboot
- Commits end with the `Co-Authored-By` line; the user pushes
- Documents in the user's style (short, plain, "jetson", "cam", "sec")

## Living documents

- Feature log: https://claude.ai/artifact/86Jomn6Vv4MAWmZ6MRhYbk
- Design guide: https://claude.ai/artifact/RdQb3WdEg6U8rgyYyKD2Jg
- Deck (out of date; corrections in `design-docs/Containerising the vision platform - corrections 23 Nov.md`): https://claude.ai/artifact/Ky3zpQfxcAWD8iCEjefEPt
- Kafka contract: https://claude.ai/artifact/LKrkVbiUJXrqgiu3a2WpgH

## Next steps

1. 24 Nov: `tools/check_daily.sh` (PPE open incidents, spill alerts per day, slow cams, refused events, temperatures at MAXN).
2. Send `docs/kafka_contract_changes.md` to the Java team; paste the updated docs from `design-docs/` into the living documents.
3. When .119 is back: VLM benchmark, vest check, realistic run.
4. Kubernetes round (K3s), once the review is done.
