# Vision AI Pipeline

**New here? Read this page from top to bottom.** You don't need to read the code. This page explains what the
system does, how its parts work together, and how to set it up and test it, step by step.

---

## 1. What it does

A work camp has many CCTV cameras, and nobody can watch them all day. This system watches the video for you.
When it sees something unsafe, it sends an **alert with a photo** within a few seconds.

| What it looks for | Its name in the system |
| --- | --- |
| A worker without a helmet or safety vest | `ppe` |
| A person lying on the ground (fell or fainted) | `man_down` |
| A spill on the floor | `spill` |
| Fire or smoke | `fire_smoke` |
| Someone working up high without a safety harness | `worker_at_height` |
| Too many people in one place | `crowd` |
| Mess left in an area that must stay clear | `housekeeping` |
| Movement where nobody should be | `motion` |

## 2. How the parts work together

```
  CCTV cameras ──video──▶ Jetson ──alerts + photos──▶ Hub ──alerts──▶ Kafka ──▶ CampNeuron
                          (runs the vision              (a central
                           pipeline; one Jetson          Jetson)
                           per ~16 cameras)
                             │
                             └──hard questions──▶ VLM
                                                  ("is that fire?" "is the harness on?")
```

- **CCTV cameras** send their live video over the network to a Jetson.
- **Jetson.** A small NVIDIA computer made for AI. Each Jetson watches about 16 cameras. It runs the **vision
  pipeline**: the program that looks at every picture, spots problems and sends alerts. In the code, a Jetson
  running the vision pipeline is called a **node** (for example `pilot-01`). The code is in the `node/` folder.
- **VLM** (vision-language model). A bigger AI that looks at one photo and answers a question in words, like
  "is there fire?". The vision pipeline asks it about the hard cases. For testing, we use a **stand-in VLM**
  that always gives the same answer.
- **Hub.** One central Jetson that collects the alerts from all the other Jetsons. It joins the alerts about one
  event into one **incident**: for example, one person standing at a height for a minute is one incident, not ten
  alerts. It shows open incidents on a web page, raises an alarm when a Jetson stops working, and passes the alerts
  on. Its code is in the `hub/` folder.
- **Kafka.** A message queue: the way the hub hands alerts over to CampNeuron, reliably and in order.
- **CampNeuron.** The camp's own system, built by another team. It decides who gets told about each alert.

Settings travel the other way. Each Jetson asks the hub: "which cameras should I watch, and what should I look
for?" Those settings are files in `hub/configs/`, one per Jetson (`pilot-01.yaml`, …).

## 3. What is in each folder

| Folder | What is in it |
| --- | --- |
| `node/` | The vision pipeline: the program that runs on each Jetson |
| `node/video/` | Reads the cameras and runs the AI models on each picture |
| `node/plugins/` | One plugin per thing it looks for (`ppe.py`, `fire_smoke.py`, …), and `base.py`: what every plugin receives and returns |
| `node/delivery/` | Saves every alert safely on the Jetson, then sends it to the hub |
| `node/monitoring/` | Checks the pipeline is healthy: broken cameras, freezes, memory; sends health reports |
| `node/settings/` | Reads the Jetson's settings from the hub |
| `hub/` | The hub's program |
| `hub/configs/` | The settings for each Jetson |
| `tests/` | Tests for the vision pipeline. They run on any computer. |
| `tools/` | Ready-made scripts: run the tests, set up a Jetson, back up the hub |
| `tools/bench/` | The test cameras and the stand-in VLM |
| `tools/lab/` | Tools for fine-tuning: record what the AI sees, then play it back |
| `config/` | Settings for the AI models |
| `parsers/` | Small C++ helpers that read the AI models' output |
| `deploy/docker/` | Docker files for the vision pipeline (Part B) |
| `deploy/k8s/` | K3s files for the vision pipeline (Part C) |
| `deploy/systemd/` | Services that start things by themselves when a Jetson switches on |
| `docs/` | More guides: how it works, settings, deployment, testing, a real camp, and maintainers' notes (see section 7) |

### The scripts in `tools/`

| Script | What it does | Used in |
| --- | --- | --- |
| `run_tests.sh` | Runs all the tests; with `--hub`, also the hub's tests | A1, A2 |
| `hub_smoke_test.py` | Sends test alerts to a hub and checks what it did with them | A2 |
| `install_node.sh` | Sets up a Jetson to run the vision pipeline. With `--check`, only reports what is missing. | A3, B |
| `run_node.sh` | Runs the vision pipeline in the terminal, for development, and restarts it when its settings change | |
| `release.sh` | Builds and tests a new version of the Docker image | B5, D4 |
| `make_node_config.py` | Makes a new Jetson's settings file from an existing one, with its own cameras | Many Jetsons |
| `jetson_inventory.sh` | Prints what a Jetson has: model, memory, software, disks, network. Changes nothing. | |
| `check_daily.sh` | Daily health report from the hub: open incidents, alerts per plugin, slow cameras, node restarts | Daily |
| `hub_backup.sh` | Backs up the hub's database (run every night) and tests that a backup can be restored | Daily |
| `bench/start_test_cameras.sh` | Starts the test cameras (the recorded video, sent as live RTSP cameras) | A3 |
| `bench/standin_vlm.py` | The stand-in VLM | A3 |
| `lab/record_poses.py`, `lab/replay.py` | Record what the AI sees in a video once, then replay it through one plugin to tune its settings in seconds | Tuning |
| `lab/rfdetr_normalise_inside.py` | Prepares the helmet-and-vest AI model so the Jetson can use it | New models |

---

## 4. Before you start

**Parts A, B and C are three different ways to run the vision pipeline. Part D is for changing it later:**

| Part | What you do | What you need | Time |
| --- | --- | --- | --- |
| **A. Test the vision pipeline** | Run the tests, start the hub, then run the vision pipeline directly on a Jetson | A Linux computer, then a Jetson | 2–3 hours |
| **B. Run it in Docker** | Pack the vision pipeline into a Docker image and test it that way | The same Jetson, after Part A | 1 hour |
| **C. Run it on K3s** | Let K3s start it, watch it and restart it, and test it that way | The same Jetson, after Part B | 1 hour |
| **D. Change the code** | Change how the vision pipeline behaves, test it, and put the new version on the Jetson | Any Linux computer, then the Jetson | As needed |

Do them **in order**: each part uses things set up in the part before. Each step ends with **"Done when"**.
Don't move on until that is true.

> **Ask the team lead first** which Jetson to use. **Never use the pilot Jetson (pilot-01) without asking.** It
> runs live tests, and a second copy of the vision pipeline there would break them.

How to use the commands below:

- Open a **terminal** (the window where you type commands).
- The grey boxes are commands. Copy one box, paste it into the terminal, and press Enter.
- Text like `<this>` means: type your own value there.
- Unless a box says otherwise, start in the project folder: `cd ~/vision-pipeline`

**Download the project** from GitHub. If it asks you to log in, ask the team lead to give you access.

```bash
git clone https://github.com/meghap-cpu/Vision_AI_Pipeline.git ~/vision-pipeline
cd ~/vision-pipeline
```

**Get these from the team lead** (you need them from step A3):
- the test video `test_clip.mp4`
- the AI model files `trt-10.3.0.26.tar.gz` and `trt-10.3.0.26.sha256` (in the team Drive folder `vision-models`)

---

## Part A: test the vision pipeline

### A1. Run the tests (any Linux computer)

There are 26 tests. Each one gives the vision pipeline a made-up situation, for example "a person without a
helmet for 12 seconds", and checks that it reacts the right way. No cameras or Jetson are needed.

1. Install what the tests need. This puts everything in a Python virtual environment, one folder inside the
   project (`.venv`), so nothing else on your computer changes:

```bash
sudo apt install -y python3-venv
python3 -m venv .venv
.venv/bin/pip install -e .      # installs what pyproject.toml lists
```

2. Run all the tests:

```bash
PY=.venv/bin/python tools/run_tests.sh
```

(On a Jetson, everything is already installed, so just type `tools/run_tests.sh`.)

**Done when:** the last line says `=== 26/26 passed`.

If a line says `FAIL`, it shows the reason. The full output is in the log folder named at the top.

### A2. Start the hub and send it test alerts (any Linux computer)

The hub always runs in **Docker**, a free tool that runs a program in a **container**: a sealed box with the
program and everything it needs. The hub has three containers: the hub program, its database (**Postgres**) and
its own Kafka for testing.

1. **Install Docker.** Skip this if `docker compose version` already works.

```bash
sudo apt install -y docker.io docker-compose-v2
sudo usermod -aG docker $USER
```

Then **log out of your computer and log back in**. You only need to do this once.

2. **Make the hub's settings file** (`hub/.env`). It holds the database password, so it is never put in Git.
   These commands make one with a random password:

```bash
cd ~/vision-pipeline/hub
cp .env.example .env
sed -i "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(openssl rand -hex 16)/" .env
sed -i "s|^HUB_PUBLIC_URL=.*|HUB_PUBLIC_URL=http://localhost:8100|" .env
```

3. **Start the hub.** The first time, Docker downloads what it needs (a few minutes).

```bash
docker compose up -d --build
curl http://localhost:8100/health
```

**Done when** it answers `{"status":"ok","database":"ok"}`. If it doesn't answer at first, wait 30 seconds and
run the `curl` line again.

4. **Send test alerts.** This script pretends to be a Jetson. It sends a short story: someone up high without a
   harness (it gets worse, then ends), a fire, a crowd that forms and leaves, and a camera that goes offline.
   Then it checks what the hub did with them.

```bash
cd ~/vision-pipeline
.venv/bin/python tools/hub_smoke_test.py
```

**Done when** lines 1, 3, 4 and 6 say `True`, and line 5 says `['fire_smoke', 'health']`. What each line means:

| Line | What it checks |
| --- | --- |
| 1 | All 7 alerts reached the hub |
| 3 | The 3 alerts about the same person became **one** incident, not three |
| 4 | The photo was saved and can be opened |
| 5 | Only the incidents that never ended (the fire, the offline camera) are still open |
| 6 | Sending the same alerts twice (as happens when the network drops) doesn't count them twice |

5. **Look at it.** Open `http://localhost:8100/` in a web browser. You see the open incidents with their photos.
   The **Close** button marks one as reviewed by a person.

6. **See what CampNeuron would receive.** This reads the first 5 alerts the hub put on Kafka (press Ctrl+C to
   stop):

```bash
cd ~/vision-pipeline/hub
docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 \
  --topic safety.alerts --from-beginning --max-messages 5
```

**Done when:** you see lines that start with `{"rule": ...` and include a `snapshot` link to the photo.

7. **Run the hub's own tests.** They use a separate test database (`vision_test`), never the real one:

```bash
cd ~/vision-pipeline
PY=.venv/bin/python tools/run_tests.sh --hub
```

**Done when:** the last line says `passed`, and nowhere says `FAILED`.

To stop the hub: `cd hub && docker compose stop`. To start it again: `docker compose up -d`.

### A3. Run the vision pipeline on a Jetson, with test cameras

From here on, work **on the Jetson**. For testing, one Jetson does everything: it is the hub, the stand-in VLM,
16 test cameras (one recorded video, played over and over) and the node running the vision pipeline. At a real
camp, the hub is its own central Jetson.

1. **Check the Jetson.** This only looks; it changes nothing. It must say `L4T 36…` (JetPack 6, the Jetson's
   operating system) and `DeepStream 7.1` (NVIDIA's software for AI on video). Lines that say "to do" are fine:
   the next steps take care of them.

```bash
tools/install_node.sh --check
```

2. **Run the tests and start the hub** on the Jetson: A1 step 2 (just type `tools/run_tests.sh`), then A2 steps
   1–3. Then add this line to `hub/.env`, so the hub's live page follows camera `cam08`:

```bash
echo "DEMO_CAMERA=cam08" >> hub/.env && (cd hub && docker compose up -d)
```

3. **Start the stand-in VLM.** Two copies run: a main one and a backup, like at a real camp.

```bash
sed "s/VP_USER/$USER/g" deploy/systemd/vp-standin-vlm@.service | sudo tee /etc/systemd/system/vp-standin-vlm@.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now vp-standin-vlm@8001 vp-standin-vlm@8002
```

4. **Start the 16 test cameras.** They send video the same way real CCTV cameras do (**RTSP**). Put the video
   at `~/Videos/vision-pipeline/test_clip.mp4`. Download the free video server **mediamtx** (the file ending in
   `linux_arm64` from https://github.com/bluenviron/mediamtx/releases) and unpack it into `~/mediamtx`. Then:

```bash
sudo apt install -y ffmpeg
sed "s/VP_USER/$USER/g" deploy/systemd/vp-test-cameras.service | sudo tee /etc/systemd/system/vp-test-cameras.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now vp-test-cameras
```

**Done when** this shows `16`: `pgrep -fc 'rtsp://127.0.0.1:8554/cam'`

5. **Unpack the AI model files** into your home folder, after checking the download is not damaged:

```bash
sha256sum -c trt-10.3.0.26.sha256     # must say OK
mkdir -p ~/vision-models && tar -C ~/vision-models -xzf trt-10.3.0.26.tar.gz
```

6. **Write this node's settings.** We copy the pilot's settings file, name the copy `test-01`, and point it at
   this Jetson (`127.0.0.1` means "this same computer"):

```bash
sed -e 's/^node_id: pilot-01/node_id: test-01/' -e 's/192\.168\.0\.117/127.0.0.1/g' \
    hub/configs/pilot-01.yaml > hub/configs/test-01.yaml
```

What each test camera looks for:

| Camera | Looks for |
| --- | --- |
| cam01 | movement (`motion`) |
| cam03 | a crowd (`crowd`) |
| cam05 | mess and spills (`housekeeping`, `spill`) |
| cam08 | helmet and vest (`ppe`) |
| cam09 | a person lying down (`man_down`) |
| cam11 | fire and smoke (`fire_smoke`, asks the VLM) |
| cam13 | working up high (`worker_at_height`, asks the VLM) |
| realcam | a real camera in the office. Here it shows as **offline**. That is expected. |

7. **Set up the vision pipeline on the Jetson.** This installs what it needs, builds the AI models for this
   exact Jetson (TensorRT **engines**: about **45 minutes** the first time), tells the node its name and where
   the hub is, and runs the tests again:

```bash
tools/install_node.sh --node-id test-01 --hub http://127.0.0.1:8100 --onnx ~/vision-models/trt-10.3.0.26
```

**Done when** it ends with `done: this jetson is set up like the pilot`.

8. **Start it.** It runs as a system service called `vision-node`:

```bash
sudo systemctl start vision-node
journalctl -u vision-node -f        # its log, live; press Ctrl+C to stop watching
```

**Done when** the log shows `settings from: hub` and then `starting 8 cameras`.

9. **Watch it work.** Open these in a web browser. From another computer, use the Jetson's IP address instead of
   `localhost`.

- `http://localhost:8100/` shows open incidents with photos. New ones keep coming, because the video repeats and
  shows the same people again and again.
- `http://localhost:8100/demo` shows the node `test-01` as **UP**, and the latest alerts from cam08.

**Done when:** new incidents keep appearing, with photos.

### A4. Try to break it

Do these one at a time. Each one shows the system copes with a real-life problem. You will do the same tests
again in Parts B and C; only the commands to **stop** and **start** the vision pipeline change.

| Test | Do this | What should happen |
| --- | --- | --- |
| **Fire** | `echo '{"fire": true, "smoke": true}' > /tmp/standin_vlm.json` (the stand-in VLM now answers "fire") | Within a minute, a **fire_smoke** incident for cam11 (Kitchen). To undo: `rm /tmp/standin_vlm.json` |
| **Missing harness** | `echo '{"harness": false, "helmet": true, "vest": true, "harness_confidence": "high", "helmet_confidence": "high", "vest_confidence": "high"}' > /tmp/standin_vlm.json` | A **critical** worker_at_height incident for cam13 when someone is in the high area. To undo: `rm /tmp/standin_vlm.json` |
| **A camera goes offline** | `pkill -f '8554/cam3$'` | Within about 30 seconds, a **camera_offline** alert for cam03. Turn it back on with `tools/bench/start_test_cameras.sh 16`: you get **camera_online**. |
| **The hub goes down: nothing is lost** | `cd hub && docker compose stop api-dashboard`, wait 2 minutes, then `docker compose start api-dashboard` | No alerts are lost. The Jetson keeps them and sends them all once the hub is back. |
| **The node stops** | `sudo systemctl stop vision-node` | After about 2 minutes, the `/demo` page shows it **DOWN** and a **node_down** incident appears. Start it again: `sudo systemctl start vision-node` |
| **Change a setting while it runs** | In `hub/configs/test-01.yaml`, change `min_people: 3` (cam03) to `min_people: 1`, and save | Within a minute, the node picks up the new settings and restarts by itself. A settings file with a mistake is **refused**, and the old settings stay. |

**Before Part B, switch this way of running off**, so two copies never watch the same cameras:

```bash
sudo systemctl disable --now vision-node
```

---

## Part B: run the vision pipeline in Docker

Instead of installing everything on the Jetson, we pack the vision pipeline and everything it needs into one
**Docker image**. Every Jetson then runs the exact same image, as a **container**. Two files describe it:

- `deploy/docker/Dockerfile.jetson`: the recipe for the image. Building it also runs all 26 tests inside the
  image; if one fails, the image is not made.
- `deploy/docker/compose.node.yaml`: how to start the container: with the Jetson's GPU, on the Jetson's network,
  and restarted by itself if it stops.

The image's version number is in `deploy/docker/.env` (`VERSION=0.10.0`).

You need from Part A: the hub, the stand-in VLM, the test cameras and the `test-01` settings (A3 steps 2, 3, 4
and 6), all still running.

### B1. Check the Jetson is ready for Docker

```bash
tools/install_node.sh --check --container
```

It must show `docker compose`, `in the docker group` and `docker default runtime: nvidia`. If the last one is
missing, ask the team lead: Docker must be set up to use the Jetson's GPU.

### B2. Put the AI model files in place

The container reads the AI models from a fixed folder on the Jetson:

```bash
sudo mkdir -p /var/lib/vision/models
sudo tar -C /var/lib/vision/models -xzf trt-10.3.0.26.tar.gz
```

**Done when** `ls /var/lib/vision/models/trt-10.3.0.26` lists files ending in `.onnx` and `.engine`.

### B3. Build the image and start the container

This builds the image (about 15 minutes the first time), runs the tests inside it, tells the node its name and
where the hub is, and starts it:

```bash
tools/install_node.sh --container --node-id test-01 --hub http://127.0.0.1:8100 --start
```

**Done when** it ends with `done: this jetson is set up like the pilot`, and then:

```bash
docker ps --filter name=vision-node        # STATUS must say "healthy" (after up to 5 minutes)
docker logs docker-vision-node-1 2>&1 | grep -E "settings from|starting"
```

shows `settings from: hub` and `starting 8 cameras`. The `/demo` page shows `test-01` as **UP** again, with the
new version number.

### B4. Try to break it

Do the tests from **A4** again. Only these change:

| Test | Do this | What should happen |
| --- | --- | --- |
| **The node stops** | `docker compose -f deploy/docker/compose.node.yaml stop` | After about 2 minutes, `/demo` shows it **DOWN** and a **node_down** incident appears. Start it again: `docker compose -f deploy/docker/compose.node.yaml up -d`. **Always** start it again: once stopped by hand, it stays stopped, even after the Jetson restarts. |
| **The Jetson restarts** | `sudo reboot`, then wait 3 minutes | The container starts again by itself, and `/demo` shows **UP** |

### B5. Release a new version

When the code changes, make a new image like this:

1. In `deploy/docker/.env`, raise the number, for example `VERSION=0.10.0` to `VERSION=0.10.1`.
2. Commit the change in Git.
3. Build, test and start it:

```bash
tools/release.sh --deploy
```

It refuses to build if a test fails, if the code has uncommitted changes, or if that version was already
released. To roll back: put the old number back in `deploy/docker/.env`, then run
`docker compose -f deploy/docker/compose.node.yaml up -d`.

**Before Part C, switch the Docker way off**, so two copies never watch the same cameras:

```bash
docker compose -f deploy/docker/compose.node.yaml down
```

---

## Part C: run the vision pipeline on K3s

**K3s** is a small version of **Kubernetes**: a free tool that runs containers (like the one from Part B) on one
or many Jetsons, controlled from one place. It starts each container on the right Jetson, checks every 30 seconds
that it is still working, and restarts it if it freezes. In K3s, one running container is called a **pod**.

Here we try it on **one** Jetson. For a real camp with many Jetsons, follow `docs/guidebook.md` after this.

The file that tells K3s what to run (a **manifest**) is `deploy/k8s/pilot-02.yaml`. We copy it for this Jetson.

You need from Parts A and B: the hub, the stand-in VLM, the test cameras, the `test-01` settings, the AI model
files in `/var/lib/vision/models`, and the image `local/vision-pipeline:0.10.0` (check with
`docker image ls local/vision-pipeline`).

### C1. Install K3s

```bash
sudo mkdir -p /etc/rancher/k3s
printf 'node-name: %s\ndisable: [traefik, servicelb]\n' "$(hostname)" | sudo tee /etc/rancher/k3s/config.yaml
curl -sfL https://get.k3s.io | INSTALL_K3S_VERSION=v1.37.2+k3s1 sh -
```

**Done when** `sudo kubectl get nodes` shows this Jetson as `Ready`, and `sudo kubectl get runtimeclass` lists
`nvidia` (K3s found the Jetson's GPU). (`kubectl` is the command for giving K3s orders.)

### C2. Give K3s the image

K3s keeps its own store of images, separate from Docker's. Copy the image from Part B into it:

```bash
docker save local/vision-pipeline:0.10.0 | sudo k3s ctr images import -
```

**Done when** `sudo k3s ctr images ls | grep vision-pipeline` shows `0.10.0`.

### C3. Write the manifest for this Jetson

This copies the pilot's manifest and changes it to use: this Jetson's name, the node name `test-01`, the image
you just gave K3s, and the hub on this same Jetson:

```bash
sed -e 's#192.168.0.117:5000/vision-pipeline#local/vision-pipeline#' -e 's/pilot-02/test-01/g' \
    -e "s/jetson2/$(hostname)/g" -e 's/192\.168\.0\.117/127.0.0.1/g' \
    deploy/k8s/pilot-02.yaml > deploy/k8s/test-01.yaml
sudo mkdir -p /var/lib/vision/test-01/data      # where the node keeps its alerts and photos
```

### C4. Start it

```bash
sudo kubectl apply -f deploy/k8s/test-01.yaml
sudo kubectl rollout status deploy/pipeline-test-01 -n vision --timeout=600s
```

**Done when** it says `successfully rolled out`, and this shows `settings from: hub` and `starting 8 cameras`:

```bash
sudo kubectl logs -n vision deploy/pipeline-test-01 | grep -E "settings from|starting"
```

The `/demo` page shows `test-01` as **UP** again.

### C5. Try to break it

Do the tests from **A4** again, plus these, which show what K3s adds:

| Test | Do this | What should happen |
| --- | --- | --- |
| **The pod is deleted** | `sudo kubectl delete pod -n vision -l node=test-01` | K3s starts a new pod by itself within seconds. `sudo kubectl get pods -n vision` shows a new name. |
| **The node stops** | `sudo kubectl scale deploy/pipeline-test-01 -n vision --replicas=0` | After about 2 minutes, `/demo` shows it **DOWN** and a **node_down** incident appears. Start it again: `sudo kubectl scale deploy/pipeline-test-01 -n vision --replicas=1` |
| **The Jetson restarts** | `sudo reboot`, then wait 5 minutes | K3s starts the pod again by itself, and `/demo` shows **UP** |
| **Change a setting while it runs** | As in A4 | The node restarts by itself to use the new settings. In `sudo kubectl get pods -n vision`, the `RESTARTS` number goes up by 1. That is expected. |

### C6. Switch it off

```bash
sudo kubectl delete -f deploy/k8s/test-01.yaml
```

To remove K3s from this Jetson completely: `/usr/local/bin/k3s-uninstall.sh`

When you're finished with everything, switch off the test cameras, the stand-in VLM and the hub:

```bash
sudo systemctl disable --now vp-test-cameras vp-standin-vlm@8001 vp-standin-vlm@8002
(cd hub && docker compose stop)
```

---

## Part D: change the code

Do this when the vision pipeline should **behave differently**, for example: alert for a crowd in a new way, or
look for something new.

### D1. Is it really a code change?

Many changes are only a **setting**: a number, a camera, or which plugins run on which camera. Settings live
in `hub/configs/<node>.yaml` (for example `min_people: 3`). Change the file and save it; the node picks it up from
the hub within a minute (as in A4). **No code change, no new version, no rebuild.** Use a code change only when
no setting does what you need.

### D2. Find the right file

| What you want to change | Where |
| --- | --- |
| A safety rule: when crowd, fire and smoke, PPE, man down, spill, worker at height or motion alerts | `node/plugins/<name>.py` (for example `crowd.py`) |
| A new thing to look for | A new file in `node/plugins/` (copy a short one, like `fire_smoke.py`; `base.py` explains what a plugin gets and returns), list it in `node/plugins/__init__.py`, and give it its own test |
| Reading the cameras, the AI models, the photos | `node/video/` |
| Sending alerts and photos to the hub, and keeping them when the hub is down | `node/delivery/` |
| Health checks and restarting stuck parts | `node/monitoring/` |
| Reading settings, schedules and rules | `node/settings/` |
| What the hub does with alerts (incidents, the dashboard, Kafka) | `hub/app/`. This is the hub, not the vision pipeline: after a change, run `cd hub && docker compose up -d --build` |

Every plugin has a test with the same name: `node/plugins/crowd.py` is tested by `tests/test_crowd.py`.

### D3. Change it and test it (any Linux computer)

1. Make the change.
2. Change or add a test in `tests/` that shows the new behaviour. Each test feeds the plugin made-up camera
   results and checks which alerts come out, so no Jetson or camera is needed.
3. Run all the tests:

```bash
PY=.venv/bin/python tools/run_tests.sh
```

**Done when** it ends with `=== 26/26 passed` (or more, if you added a test file). Then commit, and push:

```bash
git commit -am "crowd: count people who stand closer together"
git push
```

### D4. Put the new code on the Jetson

On the Jetson, first get the new code: `cd ~/vision-pipeline && git pull`. Then, depending on how the vision
pipeline runs there (only one way at a time):

**Directly (Part A).** The vision pipeline runs from the project folder, so a restart is enough:

```bash
tools/run_tests.sh
sudo systemctl restart vision-node
journalctl -u vision-node -f        # look for "settings from: hub" and "starting 8 cameras"
```

To go back: `git checkout <the old commit>` and restart again.

**In Docker (Part B).** The code is packed inside the image, so make a new version, as in **B5**: raise
`VERSION` in `deploy/docker/.env` (`0.10.0` → `0.10.1`), commit, then run `tools/release.sh --deploy`.

**On K3s (Part C).** Make the new image as in B5, but **without** `--deploy`, so Docker doesn't start a second
copy. Then give it to K3s and point the manifest at it:

```bash
tools/release.sh                                    # builds and tests local/vision-pipeline:0.10.1
docker save local/vision-pipeline:0.10.1 | sudo k3s ctr images import -
sed -i 's#vision-pipeline:0.10.0#vision-pipeline:0.10.1#' deploy/k8s/test-01.yaml
sudo kubectl apply -f deploy/k8s/test-01.yaml
sudo kubectl rollout status deploy/pipeline-test-01 -n vision --timeout=600s
```

**Done when** it says `successfully rolled out` and `/demo` shows `test-01` as **UP**. To go back to the
version before: `sudo kubectl rollout undo deploy/pipeline-test-01 -n vision`.

---

## Watch it live
 
Use this any time you want to see the system working, in any of the three ways to run it (A, B or C).
Start things in this order; stop them in the reverse order.
 
1. **Check what else is running on the Jetson.** Engines and the node need free GPU memory, and a shared Jetson
   may already run other containers or K3s pods.
 
```bash
docker ps
sudo kubectl get pods -A 2>/dev/null
sudo tegrastats --interval 1000 | head -3      # RAM used should be well under the total
```
 
2. **Hub:** `cd hub && docker compose up -d`, then `curl http://localhost:8100/health`
3. **Stand-in VLM and test cameras:**
 
```bash
sudo systemctl start vp-standin-vlm@8001 vp-standin-vlm@8002 vp-test-cameras
pgrep -fc 'rtsp://127.0.0.1:8554/cam'          # must show 16
```
 
4. **Node** (only ONE of these at a time):
 
```bash
sudo systemctl start vision-node                                    # Part A
docker compose -f deploy/docker/compose.node.yaml up -d             # Part B
sudo kubectl scale deploy/pipeline-test-01 -n vision --replicas=1  # Part C
```
 
**Done when** the node's log shows `settings from: hub` and `starting 8 cameras` (log commands are in section 5).
 
### What to look at
 
| Where | What you see |
| --- | --- |
| `http://localhost:8100/` | Open incidents with photos. The **Close** button marks one as reviewed. |
| `http://localhost:8100/demo` | Node `test-01` as **UP** or **DOWN**, and the latest alerts from `cam08` |
| The node's log | One line per event: settings loaded, cameras started, alerts sent, queue overruns |
| `sudo tegrastats` or `jtop` | GPU, memory and temperature while the models run |
| Kafka consumer (command in A2 step 6) | The exact messages CampNeuron would receive |
 
From another computer, use the Jetson's IP address instead of `localhost`.
 
The test video loops, so the same people keep appearing. New incidents keep arriving; that is normal.
 
---
 
## Play with it
 
Everything here is safe on a test Jetson. Do one thing at a time and watch `http://localhost:8100/` and `/demo`.
Undo each one before the next.
 
| Try this | How | What you should see |
| --- | --- | --- |
| **Make the VLM see fire** | `echo '{"fire": true, "smoke": true}' > /tmp/standin_vlm.json` | A `fire_smoke` incident for cam11 within a minute. Undo: `rm /tmp/standin_vlm.json` |
| **Remove a harness** | The `worker_at_height` JSON from the A4 table | A critical `worker_at_height` incident for cam13. Undo: `rm /tmp/standin_vlm.json` |
| **Unplug a camera** | `pkill -f '8554/cam3$'` | `camera_offline` for cam03 in about 30 seconds. Undo: `tools/bench/start_test_cameras.sh 16` |
| **Change a rule live** | Edit `min_people` for cam03 in `hub/configs/test-01.yaml` and save | The node restarts itself within a minute and uses the new value. A file with a mistake is refused. |
| **Give a camera a new job** | In `hub/configs/test-01.yaml`, copy the `use_cases` shape from another camera onto one of the test cameras | The node restarts and the new plugin runs on that camera |
| **Change the number of cameras** | Add or remove a camera entry (the test server has cam0 to cam15) | The node restarts with a new batch size. This works as long as it stays between 1 and 16. See "Engines and batch size". |
| **Kill the hub** | `cd hub && docker compose stop api-dashboard`, wait 2 minutes, start it again | No alerts are lost; the node sends the backlog when the hub returns |
| **Stop the node** | Stop it the way you started it | After about 2 minutes `/demo` shows DOWN and a `node_down` incident appears |
| **Use your own video** | Replace `~/Videos/vision-pipeline/test_clip.mp4` and restart `vp-test-cameras` | Your video plays on all test cameras |
| **Tune a plugin offline** | The `tools/lab/` scripts record what the AI sees once and replay it through one plugin | Faster rule tuning without live video (read each script's header for its arguments) |
 
Settings changes need no rebuild and no new version. Only a code change needs Part D.
 
---
 
## Engines and batch size
 
An **engine** is an AI model built by TensorRT for one exact Jetson. Engines are built on the Jetson itself, never copied.
 
**The rule.** The node gives `nvstreammux` and the main `nvinfer` a batch size equal to the **number of cameras** in
its hub settings (`batch_size=len(cams)` in `node/video/pipeline.py`). Every engine must accept that batch size.
 
| Engine | Input | Accepted batch (min / opt / max) |
| --- | --- | --- |
| `yolo26s_b16_fp16.engine` | `images` 640x640 | 1 / 8 / 16 |
| `ppe-rgb01_b16_fp16.engine` | `image` 560x560 | 1 / 8 / 16 |
| `spill_yolo26n_b16_fp16.engine` | `images` 640x640 | 1 / 4 / 16 |
| `pose-rgb01_b32_fp16.engine` | `image` 256x192 | 1 / 16 / 32 (batches people, not cameras) |
 
So a node can watch 1 to 16 cameras without a rebuild. For more than 16 cameras, rebuild with a larger max.
 
**Check an engine's real range** (a plain `trtexec --shapes` test can pass even when the range is wrong):
 
```bash
MODEL_DIR=/var/lib/vision/models/trt-10.3.0.26
docker run --rm --runtime nvidia -v "$MODEL_DIR:/m" -w /m --entrypoint python3 \
  local/vision-pipeline:0.10.0 -c '
import sys, tensorrt as trt
rt = trt.Runtime(trt.Logger(trt.Logger.ERROR))
for f in sys.argv[1:]:
    e = rt.deserialize_cuda_engine(open(f, "rb").read())
    for i in range(e.num_io_tensors):
        n = e.get_tensor_name(i)
        if e.get_tensor_mode(n) == trt.TensorIOMode.INPUT:
            print(f, n, e.get_tensor_shape(n), e.get_tensor_profile_shape(n, 0))' yolo26s_b16_fp16.engine
```
 
A first number of `-1` means the batch size is dynamic. The profile shows (min, opt, max).
 
**Building an engine by hand** (the installer does this for you):
 
- Build **one engine at a time** and keep the GPU otherwise idle. Two builds at once, or a build next to a busy
  node, make TensorRT skip kernels with "insufficient memory" and end with `Error Code 10`.
- Use the low-memory flags that work on this Jetson:
 
```bash
docker run --rm --runtime nvidia -v "$MODEL_DIR:/m" -w /m \
  --entrypoint /usr/src/tensorrt/bin/trtexec local/vision-pipeline:0.10.0 \
  --onnx=yolo26s.onnx --saveEngine=yolo26s_b16_fp16.engine --fp16 \
  --minShapes=images:1x3x640x640 --optShapes=images:8x3x640x640 --maxShapes=images:16x3x640x640 \
  --memPoolSize=workspace:1024 --builderOptimizationLevel=1 --maxAuxStreams=0 --avgTiming=1 \
  --skipInference
```
 
- A bigger `--memPoolSize` does **not** help; it can make a failing build worse.
- Level 1 builds faster but may give a slightly slower engine. Compare with `trtexec --loadEngine=... --shapes=...
  --duration=10` before keeping it.
- The build log is `models/build_<name>.log` (bare node) or `/var/lib/vision/models/trt-<TRT>/build_<name>.log`.
 
**Keep the pieces consistent.** `batch-size` in `config/pgie_*.txt`, the engine's profile and the camera count in
the hub settings must agree. `config/node.yaml` and `data/config_cache.yaml` are only fallbacks; the live settings
come from `hub/configs/<node>.yaml` through the hub.
 
---
 

## 5. If something goes wrong

| You see | Do this |
| --- | --- |
| `permission denied` when you run `docker` | You didn't log out and back in after installing Docker (A2, step 1) |
| `set POSTGRES_PASSWORD in hub/.env` | The hub's settings file is missing or empty. Do A2, step 2 again. |
| `curl: (7) Failed to connect` | The hub isn't running, or is still starting. Wait 30 seconds. If it still fails, look with `cd hub && docker compose ps` and `docker compose logs --tail 30 api-dashboard` |
| The hub keeps restarting, and its log says `column ... does not exist` | This computer has a hub database from an older version. **On your own test computer only**, wipe it with `cd hub && docker compose down -v` (this deletes everything the hub saved), then `docker compose up -d`. Never do this on the pilot or at a real camp. |
| `port 8100 already in use` | Another hub is already running. `docker ps` shows which one. |
| A test says `FAIL` | Read its log: the folder is named at the top of the test output. |
| No incidents appear on the Jetson | Check the test cameras: `pgrep -fc 'rtsp://127.0.0.1:8554/cam'` must show 16. Then read the vision pipeline's log (Part A: `journalctl -u vision-node -n 50`; Part B: `docker logs --tail 50 docker-vision-node-1`; Part C: `sudo kubectl logs -n vision deploy/pipeline-test-01 --tail 50`) |
| Every alert arrives twice | Two copies of the vision pipeline are running. Only one way may run at a time: switch the others off (end of A4 and of B5). |
| Part C: the pod stays at `ContainerCreating` or `Pending` | `sudo kubectl describe pod -n vision -l node=test-01` and read the last lines. Usually a missing folder (C3) or an image K3s doesn't have (C2). |
| The Jetson's disk is full | Each rebuild leaves the old 5 GB image behind. Remove old ones with `docker image prune -f` |
| `Error Code 10: Could not find any implementation for node ...` while building an engine, with many `insufficient memory` warnings | Another GPU job was running. Check `ps aux \| grep trtexec`, `docker ps` and `tegrastats`. Build one engine at a time, with the low-memory flags in "Engines and batch size". A bigger `--memPoolSize` does not help. |
| `nvinfer` warns about batch size or the engine profile | The number of cameras is outside the engine's min/max. Check the engine's range (see "Engines and batch size") and the number of cameras in `hub/configs/<node>.yaml`. |
| The node logs `starting N cameras` with a number you didn't expect | The hub settings, not `config/node.yaml`, decide the cameras. Look at `hub/configs/<node>.yaml`. |
| An engine build is very slow (many minutes) | Normal for the first build (about 45 minutes for all four). Check the Jetson is in MAXN (`nvpmodel -q`) and run `sudo jetson_clocks`. |
| The model or engine is missing after unpacking `trt-*.tar.gz` | The tarball holds ONNX files; engines are built on the Jetson by `tools/install_node.sh`. |
| Something else is already using the GPU (other containers or K3s pods) | Ask the owner before stopping them. A shared Jetson needs free memory for builds and for the node. |

Still stuck? Write down what you typed and copy the last 20 lines it printed, then ask.

## 6. Words you will see

| Word | What it means |
| --- | --- |
| Jetson | A small NVIDIA computer made for AI |
| Vision pipeline | The program on each Jetson that watches the cameras and sends alerts |
| Node | A Jetson running the vision pipeline (`pilot-01`, `test-01`, …) |
| Hub | The central Jetson that collects every alert |
| Alert | One warning from a node, with a photo |
| Incident | All the alerts about one event, from start to end |
| Plugin | The part of the vision pipeline that looks for one thing, like helmets or fire |
| VLM | Vision-language model: an AI that answers questions about a photo |
| Stand-in VLM | A fake VLM for testing, that always gives the same answer |
| RTSP | The way CCTV cameras send live video over the network |
| Engine | An AI model prepared for one exact Jetson model (by NVIDIA's TensorRT) |
| Kafka | The message queue the hub uses to hand alerts to CampNeuron |
| Postgres | The database where the hub keeps alerts and incidents |
| Docker | A tool that runs programs in containers |
| Image / container | An image is the packed program; a container is that image running |
| K3s / Kubernetes | A tool that runs containers on one or many computers and keeps them working |
| Pod | K3s's name for one running container |
| Manifest | A file that tells K3s what to run and how |
| Terminal | The window where you type commands |

## 7. Want to know more?

- [docs/architecture.md](docs/architecture.md): how the parts work inside, what happens to one alert, how it heals itself
- [docs/configuration.md](docs/configuration.md): every setting, where it lives, and what happens when it changes
- [docs/deployment.md](docs/deployment.md): what runs where, the three ways to run it, releases and rollbacks, the hub's backups
- [docs/testing.md](docs/testing.md): every test, what it covers, and how to write a new one
- [docs/guidebook.md](docs/guidebook.md): setting up a real camp with many Jetsons
- [docs/maintainers.md](docs/maintainers.md): the Kubernetes design decisions
