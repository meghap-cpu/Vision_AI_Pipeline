# Deployment

Where each part runs, the three ways to run the vision pipeline, and how to release and roll back. The commands
to try each way on one Jetson are in the [README](../README.md) (Parts A to D). Setting up a whole camp, step by
step, is in [guidebook.md](guidebook.md).

## What runs where at a camp

| Machine | Containers | Started by |
| --- | --- | --- |
| **Central Jetson** | `api-dashboard` (the hub, port 8100), `postgres`. `kafka` only for testing: in production the hub sends to CampNeuron's Kafka (`KAFKA_BOOTSTRAP` in `hub/.env`) | `docker compose up -d` in `hub/` |
| **VLM Jetsons** (2 to 4) | vLLM with Qwen3-VL-4B. Each node has a main and a backup VLM (`vlm.url`, `vlm.backup_url` in its settings) | Set up separately: not in this repo |
| **Edge Jetsons** (N) | One vision pipeline each, up to 16 cameras | systemd, Docker or K3s (below) |

The hub is self-contained: everything it needs is in `hub/`, so it is built and started directly. The vision
pipeline needs the Jetson prepared first (parsers, folders, models, engines), which is why it goes through
`tools/install_node.sh`.

## Three ways to run the vision pipeline

| | **Directly** (README Part A) | **Docker** (Part B) | **K3s** (Part C) |
| --- | --- | --- | --- |
| How | `python3 -m node.main` from the project folder | Image `local/vision-pipeline:<VERSION>`, `deploy/docker/compose.node.yaml` | The same image, `deploy/k8s/<node>.yaml` |
| Started at boot by | `vision-node.service` (systemd) | Docker (`restart: unless-stopped`) | K3s |
| Frozen loop detected by | The node's own watchdog (exit 1) | The same, plus Docker's health check | The same, plus K3s's liveness probe |
| Libraries come from | The Jetson (JetPack, DeepStream) | The image: the same on every Jetson | The image |
| Update | `git pull` and restart | `tools/release.sh --deploy` | `tools/release.sh`, import, `kubectl apply` |
| Roll back | `git checkout` an older commit | The old `VERSION` and `compose up -d` | `kubectl rollout undo` |
| Extra disk | None | About 6 GB for the image | About 6 GB more: K3s keeps its own copy |
| Use it for | Development, Jetsons short of disk | The pilot today | Many Jetsons managed from one place |

**Only one way may run on a Jetson at a time.** Two copies would read the same cameras and send every alert twice.

## Files on an edge Jetson

Nothing below is in Git. Each Jetson keeps its own.

| What | Run directly | Docker and K3s |
| --- | --- | --- |
| Who this Jetson is | `config/bootstrap.yaml` | `/var/lib/vision/bootstrap.yaml` (mounted read-only) |
| Outbox, photos, copies of the settings | `data/` | `/var/lib/vision/data` (K3s: `/var/lib/vision/<node>/data`) |
| AI models and engines | `models/` | `/var/lib/vision/models/trt-<TRT>` (mounted read-only) |
| Heartbeat | `/dev/shm` | `/dev/shm` (K3s: a memory-backed `emptyDir`) |

**Engines are built on each Jetson, never copied.** An engine only works on the Jetson model and TensorRT version
it was built with. The image's TensorRT (10.3.0.26) differs from the host's (10.3.0.30), so a container node gets
its own `trt-10.3.0.26` folder. Building all engines takes about 45 minutes the first time.

## Setting up an edge Jetson: tools/install_node.sh

```bash
tools/install_node.sh --check [--container]                     # report only, changes nothing
tools/install_node.sh [--container] --node-id edge-02 --hub http://<hub>:8100 --onnx <models folder> [--start]
```

It is safe to run again: every step checks first and skips what is already done.

| Step | What it does | Why |
| --- | --- | --- |
| 1–3 | Checks the Jetson matches the pilot (JetPack 6, DeepStream 7.1), installs system and Python packages | Stops early with a clear message |
| 4 | Compiles `parsers/*.cpp` into `.so` files | They read the models' output. The image copies them in, and it has no CUDA headers to compile them itself |
| 4b (`--container`) | Builds the image, makes `/var/lib/vision/…` | The container mounts these folders |
| 5–6 | Copies the ONNX models, builds the engines | Engines are per Jetson |
| 7 | Locks the clocks at full speed (MAXN, `jetson-clocks.service`) | Steady frame rates |
| 8 | Writes `bootstrap.yaml` | Who this Jetson is, where its settings are |
| 9 | Installs the boot service (`vision-node.service`), when run directly | Starts at boot |
| 10 | Runs every test: on the Jetson, and with `--container` inside the image | Never starts code that fails a test |
| 11 (`--start`) | Starts the node | |

Each new node also needs its settings on the hub. Make them from an existing node's with
`tools/make_node_config.py` (it picks cameras, renumbers them, and sets the node name, hub and VLM), and add the
node to `hub/configs/failover.yaml`.

## Versions and releases

A version number names **one exact build**. It is set in `deploy/docker/.env` (`VERSION=0.10.0`) and used once.

```bash
# raise VERSION in deploy/docker/.env, commit, then:
tools/release.sh            # build and test only: the running node is not touched
tools/release.sh --deploy   # ... then replace the running container with it
```

`tools/release.sh` refuses when:
- the code has uncommitted changes, or untracked files that would go into the image;
- the version was already released (a Git tag `node-v<VERSION>`, or an image with that name);
- a test fails, on the Jetson or inside the image's test stage.

It then builds the image, checks `pyds` imports in it, checks the image carries the commit, and tags the commit
`node-v<VERSION>` (push the tag with `git push origin node-v<VERSION>`). With `REGISTRY` set in `deploy/docker/.env`, it also pushes the image, so every Jetson pulls the
same build.

Every health report names the running version and commit (`node/monitoring/version.py`), so the hub can show which
Jetson runs what, for example halfway through a rollout. A node run directly reports version `bare`.

### The image: deploy/docker/Dockerfile.jetson

| Stage | Built from | Holds |
| --- | --- | --- |
| `base` | NVIDIA's DeepStream 7.1 image for Jetson | DeepStream, `pyds`, the Python packages, and the code: `node/`, `config/`, the compiled `parsers/` |
| `test` | `base` + `tests/` | Runs every node test while building. Used by `release.sh` and `install_node.sh` |
| `node` | `base` | What runs: the health check and the start command. Never models, engines, data or settings: those are mounted |

Health check: `python3 -m node.monitoring.heartbeat` (exit 0 if the node's main loop beat in the last
60 seconds).

### Rolling out to many Jetsons

1. Release on one Jetson (`release.sh --deploy`) and watch it for a day (`tools/check_daily.sh` on the hub).
2. Then update the others one at a time. While a node restarts, its alerts wait in its outbox; nothing is lost.
3. If something is wrong, roll back that Jetson. The hub's `/demo` page and the health reports show which version
   each runs.

With K3s, set the new image in each Jetson's manifest and `kubectl apply` it. The `kubernetes.io/change-cause`
annotation in the manifest says why, and shows up in `kubectl rollout history`.

## The hub

```bash
cd hub
cp .env.example .env              # then fill in POSTGRES_PASSWORD and HUB_PUBLIC_URL (see configuration.md)
docker compose up -d --build
curl http://localhost:8100/health
```

To update it: `git pull`, then `docker compose up -d --build` again. The database tables are kept.

**Back it up.** `tools/hub_backup.sh` dumps Postgres (about 50 MB), checks the dump reads, and drops old dumps.
Run it nightly from cron, and test a restore now and then with `tools/hub_backup.sh --restore-test`. The dumps are
kept on the central Jetson, so they protect against a broken database but not a lost disk: copy them off the
machine too. The restore steps are at the top of the script.

**Every day.** `tools/check_daily.sh` prints the last 24 hours from the hub: open incidents, alerts per use case,
slow cameras, refused alerts, node restarts and temperatures. It only reads.

## Before a real camp

- An SSD on every edge Jetson: the image needs about 6 GB, K3s another 6 GB, and photos fill the rest.
- `HUB_PUBLIC_URL` set to the hub's real address, and `KAFKA_BOOTSTRAP` to CampNeuron's Kafka.
- No camera passwords in Git: `hub/configs/` is committed.
- Nightly hub backups, copied off the central Jetson.
- Each node's spare in `hub/configs/failover.yaml`, and the failover tested by unplugging a node
  ([guidebook.md](guidebook.md), step 9).
- The Kubernetes design decisions are in [maintainers.md](maintainers.md).
