# Vision_AI_Pipeline

**New here? Read this page from top to bottom.** You do not need to read the code. It explains what the system
does, how the pieces fit together, and how to set it up and test it step by step.

---

## 1. What this system does

Work camps have many security cameras and nobody can watch them all day. This system watches the video for you
and raises an **alert with a photo** within a few seconds when it sees something unsafe:

| What it looks for | Name in the code |
| --- | --- |
| Worker without a helmet or safety vest | `ppe` |
| Person lying on the ground (fell or collapsed) | `man_down` |
| Spill on the floor | `spill` |
| Fire or smoke | `fire_smoke` |
| Someone working at height without a harness | `worker_at_height` |
| Too many people in one place | `crowd` |
| Mess left in an area that must stay clear | `housekeeping` |
| Movement where nobody should be | `motion` |

## 2. How the pieces fit together

```
  Cameras ──video──▶ Camera computer ──alerts + photos──▶ Hub ──alerts──▶ CampNeuron
                     (a Jetson, one per                  (one central        (the camp's main
                      ~16 cameras)                         computer)           system)
                          │
                          └──hard questions──▶ "Second opinion" AI
                                               (is that fire? is the harness on?)
```

- **Camera computer** (also called the *node*; code in `node/`). It is a small AI computer called a **Jetson**. It
  watches the cameras, spots problems and sends alerts. It only runs on a Jetson, because it needs NVIDIA's
  video-AI software.
- **Second-opinion AI** (also called the *VLM*). It is a bigger AI that looks at a photo and answers a question
  like "is there fire?". For testing, we use a **stand-in** that always gives the same answer
  (`tools/bench/standin_vlm.py`).
- **Hub** (code in `hub/`). It collects every alert, groups related alerts into one **incident**, shows them on a
  web page, notices when a camera computer stops working, and passes alerts on to CampNeuron. It runs on any
  computer that has Docker.
- **CampNeuron** is the camp's main system, which another team builds. The hub hands alerts over through a
  message queue called **Kafka** (`safety.alerts`). During testing, the hub runs its own Kafka.

Settings travel the other way. Each camera computer asks the hub which cameras to watch and what to look for. Those
settings are files in `hub/configs/`, one per camera computer.

## 3. What is in each folder

| Folder | What is in it |
| --- | --- |
| `node/` | The camera computer's program. `main.py` starts it; `worker.py` runs the plugins; `vlm.py` asks the second-opinion AI. |
| `node/video/` | Reads the cameras, runs the AI models on each frame, and sends what they find to the right plugin |
| `node/plugins/` | One file for each thing it looks for (`ppe.py`, `man_down.py`, `spill.py`, …) |
| `node/delivery/` | Keeps every alert safe on disk until the hub has it, then sends it (with its photo) |
| `node/monitoring/` | Checks the program is healthy: dead cameras, frozen loops, memory, health reports to the hub |
| `node/settings/` | Reads the settings from the hub: which cameras, which rules, when each one is active |
| `hub/` | The hub: its program (`app/`), its tests and its settings (`.env`) |
| `hub/configs/` | The settings for each camera computer (`pilot-01.yaml`, …) |
| `tests/` | Tests for the camera computer's program. They run on any PC, with no cameras or GPU. |
| `tools/` | Helper scripts: run tests, set up a Jetson, back up the hub |
| `tools/bench/` | The test bench: fake cameras and the stand-in AI |
| `tools/lab/` | Tuning helpers: record what the AI sees in a video, replay it through one plugin |
| `config/` | Settings for the AI models |
| `parsers/` | Small C++ helpers that read the AI models' output |
| `deploy/docker/` | Recipe for packaging the camera computer's program (Docker image), and its version (`.env`) |
| `deploy/k8s/` | Start files for Kubernetes (running many Jetsons from one place) |
| `deploy/systemd/` | Services that start things when a Jetson boots (fake cameras, stand-in AI, full-speed clocks) |
| `docs/` | More guides: `HANDOFF.md` (where things stand), `ROADMAP.txt`, `guidebook.md` (full multi-Jetson site) |

---

## 4. How to test it: three levels

Do the levels **in order**. Each one ends with **Done when**: do not move on until that is true.

| Level | What it proves | Needs | Time |
| --- | --- | --- | --- |
| **1** | The program's logic is correct | Any Linux PC | 15 min |
| **2** | The hub receives, stores and forwards alerts | Any Linux PC with Docker | 20 min |
| **3** | The whole system works with (fake) cameras | A Jetson (ask the team lead which one) | 1–2 hours |

How to read the commands:

- Grey boxes are commands. Copy them, paste them into a terminal, press Enter.
- Text like `<this>` means: put in your own value.
- All commands start in the project folder (`cd ~/vision-pipeline`) unless the box says otherwise.

### Level 0: get the project

The project is on GitHub. If the command asks for a login, ask the team lead to give your GitHub account access.

```bash
git clone https://github.com/meghap-cpu/Vision_AI_Pipeline.git ~/vision-pipeline
cd ~/vision-pipeline
```

---

### Level 1: run the tests (any Linux PC)

There are 26 tests. Each one feeds made-up detections (for example "a person, no helmet, 12 seconds") to one part
of the program and checks it reacts correctly. They need no cameras and no GPU.

1. Install Python's tools, and make a private Python folder for this project so nothing on your PC changes:

```bash
sudo apt install -y python3-venv
python3 -m venv .venv
.venv/bin/pip install numpy pyyaml opencv-python-headless
```

2. Run all tests:

```bash
PY=.venv/bin/python tools/run_tests.sh
```

(On a Jetson, the system Python already has everything, so plain `tools/run_tests.sh` works.)

**Done when:** the last line says `=== 26/26 passed`.

If one says `FAIL`, the line shows the reason, and the full output is in the log folder named at the top
(`/tmp/tests_…/<test name>.log`).

---

### Level 2: run the hub and send it fake alerts (any Linux PC with Docker)

1. **Install Docker** (skip if `docker compose version` already works):

```bash
sudo apt install -y docker.io docker-compose-v2
sudo usermod -aG docker $USER
```

Then **log out and log in again** (needed once, so you can use Docker without `sudo`).

2. **Make the hub's settings file.** It holds a password, so it is never in Git. These commands make one with a
   random password:

```bash
cd ~/vision-pipeline/hub
cp .env.example .env
sed -i "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(openssl rand -hex 16)/" .env
sed -i "s|^HUB_PUBLIC_URL=.*|HUB_PUBLIC_URL=http://localhost:8100|" .env
```

3. **Start the hub.** It starts 3 parts: the hub program, its database (Postgres) and its own Kafka. The first
   start downloads them (a few minutes).

```bash
docker compose up -d --build
curl http://localhost:8100/health
```

**Done when** it answers `{"status":"ok","database":"ok"}`. (Right after starting, wait 30 seconds and try again.)

4. **Send fake alerts.** This script pretends to be a camera computer and sends a short story: someone at height
   without a harness (it gets worse, then ends), a fire, a crowd that comes and goes, and a camera that goes
   offline. Then it checks what the hub did with them.

```bash
cd ~/vision-pipeline
.venv/bin/python tools/hub_smoke_test.py
```

**Done when** you see `True` on lines 1, 3, 4 and 6, and line 5 says `['fire_smoke', 'health']`. What each line
checks:

| Line | It checks |
| --- | --- |
| 1. delivered | All 7 alerts reached the hub |
| 3. escalation kept as one incident | Three alerts about the same person became **one** incident, not three |
| 4. snapshot served | The photo was saved and can be opened |
| 5. still open | Only the problems that never ended (fire, camera offline) are still open |
| 6. no duplicates | Sending the same alerts twice (as after a network hiccup) does not double them |

5. **Look at it.** Open `http://localhost:8100/` in a browser. You see the open incidents with their photos. The
   **Close** button marks one as reviewed.

6. **See what CampNeuron would receive.** This shows the first 5 alerts the hub passed on (press Ctrl+C to stop):

```bash
cd ~/vision-pipeline/hub
docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 \
  --topic safety.alerts --from-beginning --max-messages 5
```

**Done when:** you see lines starting with `{"rule": ...` that include a `snapshot` link.

7. **Run the hub's own tests.** They use a separate scratch database, never the real one:

```bash
cd ~/vision-pipeline
PY=.venv/bin/python tools/run_tests.sh --hub
```

**Done when:** the last line says `passed` with no `FAILED`.

To stop the hub: `cd hub && docker compose stop`. To start it again: `docker compose up -d`.

---

### Level 3: the whole system on a Jetson, with fake cameras

> **Ask the team lead first** which Jetson to use. **Never use the pilot Jetson (pilot-01) without asking:** it
> runs live tests, and starting a second copy there breaks them.

On this test bench, one Jetson does everything: hub, stand-in AI, 16 fake cameras (a recorded video played in a
loop) and the camera computer.

You need from the team lead:
- the test video `test_clip.mp4`
- the AI model files `trt-10.3.0.26.tar.gz` and `trt-10.3.0.26.sha256` (team Drive folder `vision-models`)

1. **Check the Jetson.** This only reports and changes nothing. It must say JetPack 6 (`L4T 36…`) and DeepStream
   7.1. Other "to do" lines are fine: later steps fix them.

```bash
tools/install_node.sh --check --container
```

2. **Run the tests** (Level 1, using `tools/run_tests.sh` without `PY=`), then **start the hub** (Level 2, steps
   2–3). In `hub/.env`, also add this line, so the live page follows camera `cam08`:

```bash
echo "DEMO_CAMERA=cam08" >> hub/.env && (cd hub && docker compose up -d)
```

3. **Start the stand-in AI** on ports 8001 (main) and 8002 (backup):

```bash
sed "s/VP_USER/$USER/g" deploy/systemd/vp-standin-vlm@.service | sudo tee /etc/systemd/system/vp-standin-vlm@.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now vp-standin-vlm@8001 vp-standin-vlm@8002
```

4. **Start the 16 fake cameras.** Put the video at `~/Videos/vision-pipeline/test_clip.mp4`, and the `mediamtx`
   program (download the `linux_arm64` file from https://github.com/bluenviron/mediamtx/releases) unpacked in
   `~/mediamtx`. Then:

```bash
sudo apt install -y ffmpeg
sed "s/VP_USER/$USER/g" deploy/systemd/vp-test-cameras.service | sudo tee /etc/systemd/system/vp-test-cameras.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now vp-test-cameras
```

**Done when** `pgrep -fc 'rtsp://127.0.0.1:8554/cam'` shows `16`.

5. **Put the AI model files in place:**

```bash
sha256sum -c trt-10.3.0.26.sha256     # must say OK
sudo mkdir -p /var/lib/vision/models
sudo tar -C /var/lib/vision/models -xzf trt-10.3.0.26.tar.gz
```

6. **Write the camera computer's settings.** We copy the pilot's file, give it the name `test-01` and point it at
   this Jetson (`127.0.0.1` means "this same machine"):

```bash
sed -e 's/^node_id: pilot-01/node_id: test-01/' -e 's/192\.168\.0\.117/127.0.0.1/g' \
    hub/configs/pilot-01.yaml > hub/configs/test-01.yaml
```

What each fake camera looks for in this file:

| Camera | Looks for |
| --- | --- |
| cam01 | movement |
| cam03 | crowd |
| cam05 | mess, spill |
| cam08 | helmet and vest |
| cam09 | person lying down |
| cam11 | fire and smoke (asks the stand-in AI) |
| cam13 | working at height (asks the stand-in AI) |
| realcam | a real camera on the office network. On the test bench it shows as **offline**; that is expected. |

7. **Set up and start the camera computer.** This packages the program, writes down the computer's name and hub,
   runs the tests again and starts it. The first time takes a while (about 20–60 minutes).

```bash
tools/install_node.sh --container --node-id test-01 --hub http://127.0.0.1:8100 --start
```

**Done when** it ends with `done: this jetson is set up like the pilot`, and this shows `settings from: hub` and
`starting`:

```bash
docker logs docker-vision-node-1 2>&1 | grep -E "settings from|starting"
```

8. **Watch it work.** Open these in a browser (use the Jetson's address if you are on another computer):

- `http://<jetson-address>:8100/` shows open incidents with photos. New ones keep appearing: the video loops, so
  it shows people over and over.
- `http://<jetson-address>:8100/demo` shows the camera computer as **UP** and the latest alerts from cam08.

**Done when:** new incidents keep appearing, with photos.

#### Level 3 tests: try to break it

Do these one at a time. Each one proves the system copes with a real problem.

| Test | Do this | What should happen |
| --- | --- | --- |
| **Fake fire** | `echo '{"fire": true, "smoke": true}' > /tmp/standin_vlm.json` | Within a minute a **fire_smoke** incident on cam11 (Kitchen). Undo: `rm /tmp/standin_vlm.json` |
| **Missing harness** | `echo '{"harness": false, "helmet": true, "vest": true, "harness_confidence": "high", "helmet_confidence": "high", "vest_confidence": "high"}' > /tmp/standin_vlm.json` | A **critical** worker_at_height incident on cam13 when someone is in the zone. Undo: `rm /tmp/standin_vlm.json` |
| **Camera breaks** | `pkill -f '8554/cam3$'` | Within about 30 seconds, a **camera_offline** alert for cam03. Restart it with `tools/bench/start_test_cameras.sh 16`, and it reports **camera_online**. |
| **Hub goes down, nothing lost** | `cd hub && docker compose stop api-dashboard`, wait 2 minutes, then `docker compose start api-dashboard` | No alerts are lost. The camera computer kept them and sends them all once the hub is back. Incidents from those 2 minutes appear. |
| **Camera computer dies** | `docker compose -f deploy/docker/compose.node.yaml stop` | After about 2 minutes, `/demo` shows it **DOWN** and a **node_down** incident appears. Start it again with `docker compose -f deploy/docker/compose.node.yaml up -d` (**always** restart it: a stopped one stays stopped, even after a reboot). |
| **Change a setting live** | In `hub/configs/test-01.yaml`, change `min_people: 3` (cam03) to `min_people: 1` and save | The camera computer picks up the new settings and restarts by itself within a minute (`docker logs -f docker-vision-node-1`). A setting with a mistake is **refused** and the old ones stay. |

When you are done, turn the test bench off:

```bash
docker compose -f deploy/docker/compose.node.yaml down
sudo systemctl disable --now vp-test-cameras vp-standin-vlm@8001 vp-standin-vlm@8002
(cd hub && docker compose stop)
```

---

## 5. If something goes wrong

| You see | Do this |
| --- | --- |
| `permission denied` with any `docker` command | You skipped the log out and log in after installing Docker (Level 2, step 1) |
| `set POSTGRES_PASSWORD in hub/.env` | The hub's settings file is missing or empty: redo Level 2, step 2 |
| `curl: (7) Failed to connect` to port 8100 | The hub is not running, or is still starting. Wait 30 s. Then look: `cd hub && docker compose ps` and `docker compose logs --tail 30 api-dashboard` |
| Hub keeps restarting; its log says `column ... does not exist` | This PC has a hub database from an older version. **On your own test PC only**, wipe it with `cd hub && docker compose down -v` (deletes all hub data), then `docker compose up -d`. Never do this on the pilot or a real site. |
| Port 8100 already in use | Another hub is running already: `docker ps` shows which one |
| A test says `FAIL` | Read its log: the path is at the top of the test output |
| No incidents on the Jetson | Check the fake cameras (`pgrep -fc 'rtsp://127.0.0.1:8554/cam'` must be 16) and the camera computer's log (`docker logs --tail 50 docker-vision-node-1`) |
| Disk full on the Jetson | Every rebuild leaves the old 5 GB package behind: `docker image prune -f` |

Still stuck? Write down what you ran and the last 20 lines of output, then ask.

## 6. Words you will see

| Word | Meaning |
| --- | --- |
| Jetson | A small NVIDIA computer made for AI. The camera computers are Jetsons. |
| Node | A camera computer (`pilot-01`, `test-01`, …) |
| Hub | The central computer that collects alerts |
| Incident | A group of alerts about one situation, from start to end (for example 3 alerts about one person at height) |
| Use case / plugin | One thing the system looks for (helmet, fire, …). One file each in `node/plugins/`. |
| VLM | The "second opinion" AI that answers questions about a photo |
| Stand-in | A fake version of something, for testing (fake cameras, fake AI) |
| Kafka | The message queue the hub uses to pass alerts to CampNeuron |
| Docker / container | A tool that runs a program in a sealed box with everything it needs |
| RTSP | The way cameras send live video over the network (`rtsp://…`) |
| Engine | An AI model prepared for one exact type of Jetson. It cannot be copied to other kinds of computer. |
| DeepStream | NVIDIA's software for running AI on video. It only runs on NVIDIA hardware. |

## 7. Where to read more

- [docs/HANDOFF.md](docs/HANDOFF.md): how it runs today, what was measured, what is next (technical)
- [docs/ROADMAP.txt](docs/ROADMAP.txt): progress and to-dos
- [docs/guidebook.md](docs/guidebook.md): setting up a real site with several Jetsons
- [docs/exit_codes.md](docs/exit_codes.md), [docs/kafka_contract_changes.md](docs/kafka_contract_changes.md):
  details for developers

---

## For maintainers

Not in git, on each jetson: `/var/lib/vision/` (data, models + engines per TensorRT version, bootstrap.yaml).
Test videos on the pilot: `~/Videos/vision-pipeline/`.

### Kubernetes: the six answers

Every K3s setting follows from these (handbook, Kubernetes 9). Decided 26 Nov, before any manifest.

| Question | Node (`node/`, one per jetson) | Hub (api-dashboard + Postgres) |
|---|---|---|
| 1. Can two copies run at once? | **No.** Both would read the same cameras, send every alert twice and share one outbox. → `Recreate`, 1 replica | **No.** Its background jobs (node monitor, retention, Kafka publisher) would run twice. → `Recreate`, 1 replica each |
| 2. Must it run on a specific machine? | **Yes.** Its cameras, its engines (built for that GPU and TensorRT) and its outbox are on that jetson. → `nodeSelector` on the hostname, one Deployment per jetson. Failover is the hub's job (node_down → another jetson takes the cameras), never K3s moving the pod | **Yes**, for Postgres: its data is on one disk. → `nodeSelector` on the hub machine |
| 3. What does it write, and must it survive? | `/app/data` (outbox, photos, settings copies): **must survive** → `hostPath` `/var/lib/vision/data`, `type: Directory` (fails if missing instead of creating an empty one). Engines: `hostPath` `/var/lib/vision/models/trt-<TRT>`, read-only. Heartbeat: `emptyDir` `medium: Memory` on `/dev/shm` (also replaces `shm_size: 1gb`) | Postgres data: **must survive** → `hostPath` (or local PV), plus a nightly backup kept off the machine. Evidence photos: must survive → `hostPath`. Kafka: test only (CampNeuron's Kafka later) |
| 4. What settings and secrets does it need? | `bootstrap.yaml` (who this jetson is) → ConfigMap per jetson. All other settings come from the hub over HTTP, not from K3s. Secrets: none yet (hub auth/TLS later → Secret) | Node settings (`hub/configs/*.yaml`) → ConfigMap (until CampNeuron sends them). `POSTGRES_PASSWORD` → Secret, never in Git |
| 5. Does it receive requests? | **No**: it only sends (hub, VLM, cameras are pulled). → no Service. `hostNetwork: true` as today, so cameras and hub are reached exactly as from the host | **Yes**: nodes post events and health to :8100. → Service (NodePort 8100, or hostNetwork), readiness on `/health`. Postgres: internal Service only |
| 6. How do we know it's alive; how long to start? | Liveness: `python3 -m node.monitoring.heartbeat` (heartbeat under 60 s old), every 30 s, 3 failures. Start-up: engines load in ~1–3 min → startup probe with the same command, up to 10 min. Exit 3 (new settings) counts as a crash in K3s: apply settings without exiting first (docs/exit_codes.md) | Liveness and readiness: `GET /health` (checks the database), start-up ~60 s |

Also needed for the node: the NVIDIA runtime class (GPU), a stop grace of 60 s (`terminationGracePeriodSeconds`), resource requests, and an SSD first (K3s keeps its own copy of the 5.4 GB image and starts deleting images above ~85% disk; the pilot is at 81%).

### Releasing node code

Raise `VERSION` in `deploy/docker/.env`, commit, then `tools/release.sh --deploy`. It refuses uncommitted code, a version
already released and any failing test (host, then inside the image's test stage); it tags the commit `node-v<VERSION>`.
Rollback: set the previous `VERSION` in `deploy/docker/.env` and `docker compose -f deploy/docker/compose.node.yaml up -d`.

### Quick start

```bash
tools/run_tests.sh                                            # node tests (~1 min)
(cd hub && docker compose up -d)                              # hub first
GIT_COMMIT=$(git describe --always --dirty) docker compose -f deploy/docker/compose.node.yaml up -d --build
tools/install_node.sh --check --container                     # what a new jetson still needs
```
