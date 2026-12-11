# Vision AI Pipeline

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
- **Jetson.** A small NVIDIA computer made for AI. Each Jetson watches up to about 16 cameras. It runs the
  **vision pipeline**: the program that looks at every picture, spots problems and sends alerts. In the code, a
  Jetson running the vision pipeline is called a **node** (for example `pilot-01`). The code is in the `node/`
  folder.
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
for?" Those settings are files in `hub/configs/`, one per Jetson (`pilot-01.yaml`, …). **These hub files decide
which cameras a node watches.** The files `config/node.yaml` and `data/config_cache.yaml` on the Jetson are only
spare copies, used when the hub cannot be reached.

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
| `models/` | The AI model files, when the vision pipeline runs directly on the Jetson (Part A) |
| `deploy/docker/` | Docker files for the vision pipeline (Part B) |
| `deploy/k8s/` | K3s files for the vision pipeline (Part C) |
| `deploy/systemd/` | Services that start things by themselves when a Jetson switches on |
| `docs/` | More guides: how it works, settings, deployment, testing, a real camp, and maintainers' notes (see section 8) |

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

**Parts A, B and C are three different ways to run the vision pipeline. Part D is for changing it later. Part E
is for watching it work and playing with it, after A, B or C:**

| Part | What you do | What you need | Time |
| --- | --- | --- | --- |
| **A. Test the vision pipeline** | Run the tests, start the hub, then run the vision pipeline directly on a Jetson | A Linux computer, then a Jetson | 2–3 hours |
| **B. Run it in Docker** | Pack the vision pipeline into a Docker image and test it that way | The same Jetson, after Part A | 1 hour |
| **C. Run it on K3s** | Let K3s start it, watch it and restart it, and test it that way | The same Jetson, after Part B | 1 hour |
| **D. Change the code** | Change how the vision pipeline behaves, test it, and put the new version on the Jetson | Any Linux computer, then the Jetson | As needed |
| **E. See it work and play with it** | Start everything, open the web pages, change settings and watch what happens | The Jetson, after A, B or C | 30 minutes |

Do A, B and C **in order**: each part uses things set up in the part before. Each step ends with **"Done when"**.
Don't move on until that is true.

**New here and just want to see it work?** Do **A1 → A2 → A3**, then **Part E**. You can skip B, C and D until
you need them.

> **Ask the team lead first** which Jetson to use. **Never use the pilot Jetson (pilot-01) without asking.** It
> runs live tests, and a second copy of the vision pipeline there would break them.

> **Check what else runs on the Jetson.** Some Jetsons also run other programs (other containers, or K3s pods
> that belong to someone else). Building the AI models, and the vision pipeline itself, need free memory. Look
> first with `docker ps` and `sudo kubectl get pods -A`, and ask the owner before stopping anything.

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
- which Jetson to use: its **IP address** and the **username** to log in with
- the test video `test_clip.mp4`
- the AI model files `trt-10.3.0.26.tar.gz` and `trt-10.3.0.26.sha256` (in the team Drive folder `vision-models`)

A3 shows where each of these files goes on the Jetson.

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

**First, get onto the Jetson and bring your files.** On your own computer, in the folder where you downloaded the
test video and the AI model files, copy them to the Jetson, then log in to it. Use the IP address and username
from the team lead:

```bash
scp test_clip.mp4 trt-10.3.0.26.tar.gz trt-10.3.0.26.sha256 <user>@<jetson IP>:~/
ssh <user>@<jetson IP>
```

You are now typing on the Jetson. Download the project there too (as in section 4), and put the files where the
next steps look for them:

```bash
git clone https://github.com/meghap-cpu/Vision_AI_Pipeline.git ~/vision-pipeline
mkdir -p ~/Videos/vision-pipeline && mv ~/test_clip.mp4 ~/Videos/vision-pipeline/
mv ~/trt-10.3.0.26.tar.gz ~/trt-10.3.0.26.sha256 ~/vision-pipeline/
cd ~/vision-pipeline
```

**Done when** `ls ~/Videos/vision-pipeline` shows `test_clip.mp4`, and `ls` shows the two `trt-10.3.0.26` files.

1. **Check the Jetson.** This only looks; it changes nothing. It must say `L4T 36…` (JetPack 6, the Jetson's
   operating system) and `DeepStream 7.1` (NVIDIA's software for AI on video). Lines that say "to do" are fine:
   the next steps take care of them.

```bash
tools/install_node.sh --check
```

2. **Start the hub** on the Jetson: do A2 steps 1–3. (The tests run later, in step 7, once the Jetson has
   everything they need.) Then add this line to `hub/.env`, so the hub's live page follows camera `cam08`:

```bash
echo "DEMO_CAMERA=cam08" >> hub/.env && (cd hub && docker compose up -d)
```

3. **Start the stand-in VLM.** Two copies run: a main one and a backup, like at a real camp.

```bash
sed "s/VP_USER/$USER/g" deploy/systemd/vp-standin-vlm@.service | sudo tee /etc/systemd/system/vp-standin-vlm@.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now vp-standin-vlm@8001 vp-standin-vlm@8002
```

4. **Start the 16 test cameras.** They send video the same way real CCTV cameras do (**RTSP**). They play the
   video at `~/Videos/vision-pipeline/test_clip.mp4` (you put it there above). Download the free video server **mediamtx** (the file ending in
   `linux_arm64` from https://github.com/bluenviron/mediamtx/releases) and unpack it into `~/mediamtx`. Then:

```bash
sudo apt install -y ffmpeg
sed "s/VP_USER/$USER/g" deploy/systemd/vp-test-cameras.service | sudo tee /etc/systemd/system/vp-test-cameras.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now vp-test-cameras
```

**Done when** this shows `16`: `pgrep -fc 'rtsp://127.0.0.1:8554/cam'`

5. **Unpack the AI model files** into your home folder, after checking the download is not damaged. The download
   holds the AI models in their general form (files ending in `.onnx`). The next step turns them into **engines**
   made for this exact Jetson, so the download has no engines in it.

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

> The test server offers 16 cameras, but the `test-01` settings use only **8** of them. That is why the log says
> `starting 8 cameras`. The number of cameras in a node's hub file is what counts (see section 5).

> **Two kinds of camera name.** The settings call a camera `cam03`; the test video it watches is
> `rtsp://127.0.0.1:8554/cam3` (no leading zero). So to switch off camera `cam03`, you stop `8554/cam3`. The test
> server's videos are numbered `cam0` to `cam15`.

7. **Set up the vision pipeline on the Jetson.** This installs what it needs, builds the AI models for this
   exact Jetson (TensorRT **engines**: about **45 minutes** the first time), tells the node its name and where
   the hub is, and runs the tests:

```bash
tools/install_node.sh --node-id test-01 --hub http://127.0.0.1:8100 --onnx ~/vision-models/trt-10.3.0.26
```

**Done when** it ends with `done: this jetson is set up like the pilot`.

If an engine fails to build, see section 5. Don't run anything else heavy on the Jetson while this step runs.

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

**Done when** `ls /var/lib/vision/models/trt-10.3.0.26` lists files ending in `.onnx`. The files ending in
`.engine` appear in the next step, when the Jetson builds them for itself (if you already did Part A, ask the team
lead whether to reuse them).

### B3. Build the image and start the container

This builds the image (about 15 minutes the first time), builds any missing AI engines (up to 45 minutes), runs
the tests inside the image, tells the node its name and where the hub is, and starts it:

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

> If K3s is already installed on this Jetson and runs other people's pods, skip C1 and ask the team lead before
> going on. Never delete or scale down pods you did not start.

The file that tells K3s what to run (a **manifest**) is `deploy/k8s/pilot-02.yaml`. We copy it for this Jetson.

You need from Parts A and B: the hub, the stand-in VLM, the test cameras, the `test-01` settings, the AI model
files in `/var/lib/vision/models`, and the image `local/vision-pipeline:0.10.0` (check with
`docker image ls local/vision-pipeline`).

### C1. Install K3s

K3s uses the Jetson's name (`hostname`) as its own. It must be small letters, numbers and `-` only: K3s refuses
names with capital letters or `_`. If yours has them, change it first, for example
`sudo hostnamectl set-hostname jetson-test`.

```bash
sudo mkdir -p /etc/rancher/k3s
printf 'node-name: %s\ndisable: [traefik, servicelb]\n' "$(hostname)" | sudo tee /etc/rancher/k3s/config.yaml
curl -sfL https://get.k3s.io | INSTALL_K3S_VERSION=v1.37.2+k3s1 sh -
```

**Done when** `sudo kubectl get nodes` shows this Jetson as `Ready`, and `sudo kubectl get runtimeclass` lists
`nvidia` (K3s found the Jetson's GPU). (`kubectl` is the command for giving K3s orders.)

If `nvidia` is missing: check that B1 shows `docker default runtime: nvidia`, then run `sudo systemctl restart k3s`
and look again. K3s only looks for the GPU when it starts.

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

**New to the code?** Read [docs/architecture.md](docs/architecture.md) first, then
[node/main.py](node/main.py). `main.py` starts the node, and its `main()` reads from top to bottom in nine
steps, each marked with a `# Step N` comment:

| Step | What the node does |
| --- | --- |
| 1 | Loads its settings, and starts the helpers that save alerts, send them to the hub and watch the cameras |
| 2 | Starts one plugin process per use case, and decides which plugins get each camera's frames |
| 3 | Builds the video pipeline: cameras → AI models → our code |
| 4 | Pose: gives the pose model a larger box around each person, then puts the real box back |
| 5 | For every video frame, sends what was found (and the picture, when a plugin needs it) to the plugins |
| 6 | Every 0.5 s, collects the plugins' alerts and restarts any plugin that crashed; every 10 s, logs speed and memory |
| 7 | Decides when to stop: a pipeline error, Ctrl+C, a frozen loop, or new settings at the hub |
| 8 | Sends a health report to the hub every 30 s |
| 9 | Runs until stopped, then shuts down cleanly |

Each plugin then runs in its own process: `node/worker.py` feeds it frames and passes its alerts back.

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

## Part E: see it work and play with it

Do this after Part A, B or C, whenever you want to watch the system work. You change a file, wait a little, and
watch what happens on the web pages and in the log. Everything here is safe on a test Jetson.

### E1. Start everything

Open a terminal in the project folder and run these one by one. Check first that nothing else is using the Jetson
(section 4).

```bash
cd ~/vision-pipeline
(cd hub && docker compose up -d)
curl http://localhost:8100/health
sudo systemctl start vp-standin-vlm@8001 vp-standin-vlm@8002 vp-test-cameras
pgrep -fc 'rtsp://127.0.0.1:8554/cam'        # must show 16
```

Then start the node **the way you set it up** (only one way at a time):

| You used | Start the node | Stop the node | Read its log |
| --- | --- | --- | --- |
| Part A (directly) | `sudo systemctl start vision-node` | `sudo systemctl stop vision-node` | `journalctl -u vision-node -f` |
| Part B (Docker) | `docker compose -f deploy/docker/compose.node.yaml up -d` | `docker compose -f deploy/docker/compose.node.yaml stop` | `docker logs -f docker-vision-node-1` |
| Part C (K3s) | `sudo kubectl scale deploy/pipeline-test-01 -n vision --replicas=1` | `sudo kubectl scale deploy/pipeline-test-01 -n vision --replicas=0` | `sudo kubectl logs -n vision deploy/pipeline-test-01 -f` |

**Done when** the log shows `settings from: hub` and `starting 8 cameras`. (In Docker, this can take up to 5
minutes: `docker ps --filter name=vision-node` must say `healthy`.)

### E2. What to keep open while you play

| What | How | What it shows |
| --- | --- | --- |
| The incidents page | Open `http://localhost:8100/` in a web browser | Every open incident with its photo. New ones keep appearing, because the test video repeats. The **Close** button marks one as reviewed. |
| The status page | Open `http://localhost:8100/demo` | Whether the node is working or stopped, and the latest alerts from camera cam08 |
| The node's log | The command in the table above | A line for every important thing the node does. Press Ctrl+C to stop watching. |
| The Jetson's load | `tegrastats` (or `jtop`) | How hard the Jetson is working and how hot it is |
| What CampNeuron would receive | The Kafka command in A2, step 6 | The exact messages the hub passes on |

From another computer, use the Jetson's IP address instead of `localhost`.

There is no window that draws boxes on the video. You see what the system found through the incidents page, the
photos and the log. To look at the plain test video from a camera, open `rtsp://<the Jetson's IP>:8554/cam8` in
the VLC player.

### E3. What you can change, and what each change needs

| What you want to change | Which file | What happens |
| --- | --- | --- |
| A number in a rule, which camera looks for what, or how many cameras there are | `hub/configs/test-01.yaml` | Save the file. Within about a minute the node restarts by itself and uses the new settings. Nothing to rebuild. |
| What the stand-in VLM answers ("fire", "no harness") | `/tmp/standin_vlm.json` | Takes effect straight away. Delete the file to go back to normal. |
| The test video | `~/Videos/vision-pipeline/test_clip.mp4`, then `sudo systemctl restart vp-test-cameras` | Your video plays on all the test cameras |
| This Jetson's name or its hub's address | `config/bootstrap.yaml` (Part A) or `/var/lib/vision/bootstrap.yaml` (Parts B and C), then restart the node | The node uses the new name or hub |
| How a rule works (for example how a crowd is counted) | The file in `node/plugins/` (for example `crowd.py`) and its test in `tests/` | Needs a code change: see Part D |
| How the cameras or AI models are read | The files in `node/video/` and `config/` | Needs a code change: see Part D |

Start with the first two rows. They show results quickly and need no new version.

### E4. Things to try, one at a time

Undo each one before you start the next.

1. **Just watch.** Open the incidents page and the status page. Wait a few minutes and see new incidents arrive.
2. **Make the VLM see fire.** Run `echo '{"fire": true, "smoke": true}' > /tmp/standin_vlm.json`. Within a minute,
   a `fire_smoke` incident appears for camera cam11. Undo it with `rm /tmp/standin_vlm.json`.
3. **Take the harness off.** Use the `worker_at_height` line from the A4 table. A critical incident appears for
   cam13. Undo it with `rm /tmp/standin_vlm.json`.
4. **Change a rule.** In `hub/configs/test-01.yaml`, change `min_people: 3` (camera cam03) to `min_people: 1` and
   save. Watch the node restart in its log, then look for more crowd incidents. Change it back when you are done.
5. **Give a camera a new job.** In `hub/configs/test-01.yaml`, copy the `use_cases` lines from one camera onto
   another. The node restarts and the new job runs on that camera.
6. **Switch a camera off.** Run `pkill -f '8554/cam3$'`. In about 30 seconds, a `camera_offline` alert appears for
   cam03. Switch it back on with `tools/bench/start_test_cameras.sh 16`.
7. **Switch the hub off.** Run `cd hub && docker compose stop api-dashboard`, wait 2 minutes, then
   `docker compose start api-dashboard`. No alerts are lost: the node keeps them and sends them when the hub is
   back.
8. **Stop the node.** Use the stop command from the table in E1. After about 2 minutes, the status page shows the
   node as stopped and a `node_down` incident appears. Start it again with the start command. In Docker, a node
   you stopped by hand stays stopped, even after the Jetson restarts, so always start it again.
9. **Change how many cameras it watches.** In `hub/configs/test-01.yaml`, add or remove a camera. The test cameras
   are `cam0` to `cam15`. The node can watch between 1 and 16 cameras. Look for `starting N cameras` in the log.
10. **Use your own video.** Replace `~/Videos/vision-pipeline/test_clip.mp4` and restart `vp-test-cameras`.
11. **Tune a rule without live video.** The scripts in `tools/lab/` record what the AI sees once, then replay it
    through one rule. Read the top of each script to see how to use it.

### E5. When you are done

Stop the node (the table in E1), then:

```bash
sudo systemctl stop vp-test-cameras vp-standin-vlm@8001 vp-standin-vlm@8002
(cd hub && docker compose stop)
```

---

## 5. The AI model files: how many cameras can one node watch?

The AI models are prepared for each Jetson by NVIDIA's TensorRT. A prepared model is called an **engine** (a file
ending in `.engine`). Engines are built **on the Jetson itself**, never copied from another one, because each
Jetson model needs its own. `tools/install_node.sh` builds them for you (about 45 minutes the first time).

**The rule.** The node works on one **batch** of pictures at a time: one picture from each camera. The size of
that batch is **the number of cameras in the node's hub file** (`hub/configs/<node>.yaml`). Every engine must
accept that size.

| Engine | What it is for | It accepts batches of (smallest / usual / largest) |
| --- | --- | --- |
| `yolo26s_b16_fp16.engine` | Finding people on every camera | 1 / 8 / 16 |
| `ppe-rgb01_b16_fp16.engine` | Helmets and vests | 1 / 8 / 16 |
| `spill_yolo26n_b16_fp16.engine` | Spills | 1 / 4 / 16 |
| `pose-rgb01_b32_fp16.engine` | A person's pose (counts people, not cameras) | 1 / 16 / 32 |

So one node can watch **1 to 16 cameras** without rebuilding anything. For more than 16 cameras, the engines must
be built again with a larger largest size.

**Look at an engine's real range.** Run this in the project folder. The folder name is the one from B2; for a
bare node (Part A), use `models` instead.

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

A first number of `-1` means the engine accepts different batch sizes. The three numbers that follow are the
smallest, usual and largest batch it accepts.

**If an engine fails to build.** The build log is `<models folder>/build_<name>.log`. A build that ends with
`Error Code 10: Could not find any implementation` and many `insufficient memory` lines usually means something
else was using the Jetson's memory, or two builds ran at the same time. To fix it:

1. Make sure no other build is running: `ps aux | grep trtexec`, and look at `docker ps` and `tegrastats`.
2. Build that one engine by hand, on its own, with these settings (example: the people engine):

```bash
docker run --rm --runtime nvidia -v "$MODEL_DIR:/m" -w /m \
  --entrypoint /usr/src/tensorrt/bin/trtexec local/vision-pipeline:0.10.0 \
  --onnx=yolo26s.onnx --saveEngine=yolo26s_b16_fp16.engine --fp16 \
  --minShapes=images:1x3x640x640 --optShapes=images:8x3x640x640 --maxShapes=images:16x3x640x640 \
  --memPoolSize=workspace:1024 --builderOptimizationLevel=1 --maxAuxStreams=0 --avgTiming=1 \
  --skipInference
```

A bigger `--memPoolSize` does **not** help, and can make a failing build worse. These settings build faster, but
the engine can be a little slower than a fully optimised one. If speed matters, compare the two with
`trtexec --loadEngine=<engine> --shapes=<input>:16x3x640x640 --duration=10` before you keep the new one.

**Keep three things in agreement:** the batch size in `config/pgie_*.txt`, the engine's range, and the number of
cameras in the node's hub file.

---

## 6. If something goes wrong

| You see | Do this |
| --- | --- |
| `permission denied` when you run `docker` | You didn't log out and back in after installing Docker (A2, step 1) |
| `set POSTGRES_PASSWORD in hub/.env` | The hub's settings file is missing or empty. Do A2, step 2 again. |
| `curl: (7) Failed to connect` | The hub isn't running, or is still starting. Wait 30 seconds. If it still fails, look with `cd hub && docker compose ps` and `docker compose logs --tail 30 api-dashboard` |
| The hub keeps restarting, and its log says `column ... does not exist` | This computer has a hub database from an older version. **On your own test computer only**, wipe it with `cd hub && docker compose down -v` (this deletes everything the hub saved), then `docker compose up -d`. Never do this on the pilot or at a real camp. |
| `port 8100 already in use` | Another hub is already running. `docker ps` shows which one. |
| A test says `FAIL` | Read its log: the folder is named at the top of the test output. |
| No incidents appear on the Jetson | Check the test cameras: `pgrep -fc 'rtsp://127.0.0.1:8554/cam'` must show 16. Then read the vision pipeline's log (the table in E1) |
| Every alert arrives twice | Two copies of the vision pipeline are running. Only one way may run at a time: switch the others off (end of A4 and of B5). |
| Part C: the pod stays at `ContainerCreating` or `Pending` | `sudo kubectl describe pod -n vision -l node=test-01` and read the last lines. Usually a missing folder (C3) or an image K3s doesn't have (C2). |
| The Jetson's disk is full | Each rebuild leaves the old 5 GB image behind. Remove old ones with `docker image prune -f` |
| An AI engine fails to build with `Error Code 10` and many `insufficient memory` lines | Something else is using the Jetson, or two builds ran together. See section 5: build that one engine alone, with the listed settings. A bigger `--memPoolSize` does not help. |
| The log has warnings about the batch size or the engine's range | The number of cameras is outside what the engines accept. Check the engines' range (section 5) and the number of cameras in `hub/configs/<node>.yaml`. |
| The log says `starting N cameras` with a number you did not expect | The hub's file for this node decides the cameras, not `config/node.yaml`. Look at `hub/configs/<node>.yaml`. |
| The first engine build takes very long | The first build takes about 45 minutes in total. Check the Jetson runs at full power (`nvpmodel -q` shows `0`) and run `sudo jetson_clocks`. |
| No `.engine` files after unpacking `trt-10.3.0.26.tar.gz` | That is expected. The download holds `.onnx` files, and `tools/install_node.sh` builds the engines on the Jetson. |
| Something else is already using the Jetson (other containers or K3s pods) | Ask the owner before stopping anything. The AI engine builds and the node both need free memory. |

Still stuck? Write down what you typed and copy the last 20 lines it printed, then ask.

## 7. Words you will see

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
| Batch | One picture from each camera, handled together. Its size is the number of cameras. |
| Kafka | The message queue the hub uses to hand alerts to CampNeuron |
| Postgres | The database where the hub keeps alerts and incidents |
| Docker | A tool that runs programs in containers |
| Image / container | An image is the packed program; a container is that image running |
| K3s / Kubernetes | A tool that runs containers on one or many computers and keeps them working |
| Pod | K3s's name for one running container |
| Manifest | A file that tells K3s what to run and how |
| Terminal | The window where you type commands |

## 8. Want to know more?

- [docs/architecture.md](docs/architecture.md): how the parts work inside, what happens to one alert, how it heals itself
- [docs/configuration.md](docs/configuration.md): every setting, where it lives, and what happens when it changes
- [docs/deployment.md](docs/deployment.md): what runs where, the three ways to run it, releases and rollbacks, the hub's backups
- [docs/testing.md](docs/testing.md): every test, what it covers, and how to write a new one
- [docs/guidebook.md](docs/guidebook.md): setting up a real camp with many Jetsons
- [docs/maintainers.md](docs/maintainers.md): the Kubernetes design decisions
