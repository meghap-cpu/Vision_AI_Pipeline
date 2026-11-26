# Vision_AI_Pipeline

AI safety monitoring for camps: CCTV cameras → Jetson edge nodes (detect) → hub (collect) → Kafka → CampNeuron.
How it runs today, what was measured and what is next: [HANDOFF.md](HANDOFF.md). Progress: [ROADMAP.txt](ROADMAP.txt).

## Layout

```
vp/             the node (Python, DeepStream): main loop, pipeline, outbox, health, heartbeat
  plugins/      one file per use case (ppe, man_down, spill, ...)
config/         DeepStream model configs + labels (in the image); bootstrap.yaml and node.yaml for a bare node (not in the image)
parsers/        C++ output parsers for DeepStream (compiled on the jetson: tools/install_node.sh)
tests/          node tests, one file each, no GPU or cameras needed: tools/run_tests.sh
docker/         the node's image (Dockerfile.jetson), compose file, .env (VERSION, TRT)
hub/            the hub: FastAPI + Postgres + Kafka (own compose, own tests); configs/ = each node's settings
tools/          setting up and running nodes: install_node.sh, run_tests.sh, check_daily.sh, services
  bench/        the pilot's test bench: fake cameras, stand-in VLM, stress, soak, network/disk drills, memory logs
  lab/          one-off experiments and tuning: record + replay poses, tracker compare, smart-record probe
docs/           exit codes, K8s test plan, Kafka contract changes
recordings/     pose recordings for tools/lab/replay.py
```

Not in git, on each jetson: `/var/lib/vision/` (data, models + engines per TensorRT version, bootstrap.yaml).
Test videos on the pilot: `~/Videos/vision-pipeline/`.

## Quick start

```bash
tools/run_tests.sh                                            # node tests (~1 min)
(cd hub && docker compose up -d)                              # hub first
GIT_COMMIT=$(git describe --always --dirty) docker compose -f docker/compose.node.yaml up -d --build
tools/install_node.sh --check --container                     # what a new jetson still needs
```
