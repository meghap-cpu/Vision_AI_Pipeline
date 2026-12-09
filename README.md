# Camera safety system

**New here? Read this page from top to bottom.** You don't need to read the code. This page explains what the
system does, how its parts work together, and how to set it up and test it, step by step.

---

## 1. What it does

A work camp has many security cameras, and nobody can watch them all day. This system watches the video for you.
When it sees something unsafe, it sends a **warning with a photo** within a few seconds.

| What it looks for | The name you will see on screen |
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
  Cameras ──video──▶ Camera computer ──warnings + photos──▶ Main computer ──warnings──▶ CampNeuron
                     (one for about                          (the "hub")                 (the camp's own
                      16 cameras)                                                         system)
                          │
                          └──hard questions──▶ Helper AI
                                               ("is that fire?" "is the harness on?")
```

There are four parts:

- **Camera computer.** A small computer made for AI, called a **Jetson**. It watches the cameras, spots problems
  and sends warnings. This program is the **vision pipeline**. It only works on a Jetson. Its code is in the
  `node/` folder.
- **Helper AI.** A bigger AI that looks at one photo and answers a question, like "is there fire?". For testing,
  we use a **pretend helper** that always gives the same answer.
- **Main computer (the "hub").** It collects every warning and joins warnings about the same event into one
  **case**: for example, one person standing at a height for a minute is one case, not ten warnings. It shows
  open cases on a web page. It notices when a camera computer stops working. And it passes the warnings on to
  CampNeuron. Its code is in the `hub/` folder.
- **CampNeuron.** The camp's own system, built by another team. It decides who gets told about each warning.

Instructions travel the other way too. Each camera computer asks the main computer: "which cameras should I
watch, and what should I look for?" The answers are kept in the `hub/configs/` folder, one file per camera
computer.

## 3. What is in each folder

| Folder | What is in it |
| --- | --- |
| `node/` | The vision pipeline: the camera computer's program |
| `node/video/` | Reads the cameras and looks at each picture |
| `node/plugins/` | One file for each thing it looks for (helmet, fire, …) |
| `node/delivery/` | Saves every warning safely, then sends it to the main computer |
| `node/monitoring/` | Checks the program is working: broken cameras, freezes, memory |
| `node/settings/` | Reads the instructions from the main computer |
| `hub/` | The main computer's program |
| `hub/configs/` | The instructions for each camera computer |
| `tests/` | Checks for the vision pipeline. They run on any computer. |
| `tools/` | Ready-made scripts: run the checks, set up a Jetson, back up the main computer |
| `tools/bench/` | The pretend cameras and the pretend helper AI, for testing |
| `tools/lab/` | Tools for fine-tuning: record what the AI sees, then play it back |
| `config/` | Settings for the AI |
| `parsers/` | Small pieces of code that help read the AI's answers |
| `deploy/docker/` | Instructions for packing the vision pipeline into Docker (Part B) |
| `deploy/k8s/` | Instructions for running it with K3s (Part C) |
| `deploy/systemd/` | Small files that start things by themselves when a Jetson switches on |
| `docs/` | More guides: `guidebook.md` (a real camp with many Jetsons) and `maintainers.md` (technical notes) |

---

## 4. Before you start

**There are three parts. Each one is a different way to run the vision pipeline:**

| Part | What you do | What you need | Time |
| --- | --- | --- | --- |
| **A. Test the vision pipeline** | Run its checks, start the main computer, then run the vision pipeline directly on a Jetson | A Linux computer, then a Jetson | 2–3 hours |
| **B. Put it in Docker** | Pack the vision pipeline into a sealed box (Docker) and test it that way | The same Jetson, after Part A | 1 hour |
| **C. Move it to K3s** | Let K3s start it, watch it and restart it, and test it that way | The same Jetson, after Part B | 1 hour |

Do them **in order**: each part uses things set up in the part before. Each step ends with **"Done when"**.
Don't move on until that is true.

> **Ask the team lead first** which Jetson to use. **Never use the pilot Jetson (pilot-01) without asking.** It
> runs live tests, and a second copy of the program there would break them.

How to use the commands below:

- Open a **terminal** (the window where you type commands).
- The grey boxes are commands. Copy one box, paste it into the terminal, and press Enter.
- Text like `<this>` means: type your own value there.
- Unless a box says otherwise, start in the project folder: `cd ~/vision-pipeline`

**Download the project.** It is stored on GitHub, a website for sharing code. If it asks you to log in, ask the
team lead to give you access.

```bash
git clone https://github.com/meghap-cpu/Vision_AI_Pipeline.git ~/vision-pipeline
cd ~/vision-pipeline
```

**Get these from the team lead** (you need them from Part A, step A3):
- the test video `test_clip.mp4`
- the AI files `trt-10.3.0.26.tar.gz` and `trt-10.3.0.26.sha256` (in the team Drive folder `vision-models`)

---

## Part A: test the vision pipeline

### A1. Run the checks (any Linux computer)

There are 26 checks. Each one gives the vision pipeline a made-up situation, for example "a person without a
helmet for 12 seconds", and checks that it reacts the right way. No cameras are needed.

1. Install what the checks need. This puts everything in one folder inside the project (`.venv`), so nothing
   else on your computer changes:

```bash
sudo apt install -y python3-venv
python3 -m venv .venv
.venv/bin/pip install numpy pyyaml opencv-python-headless
```

2. Run all the checks:

```bash
PY=.venv/bin/python tools/run_tests.sh
```

(On a Jetson, everything is already installed, so just type `tools/run_tests.sh`.)

**Done when:** the last line says `=== 26/26 passed`.

If a line says `FAIL`, it shows the reason. The full details are in the folder named at the top of the output.

### A2. Start the main computer and send it pretend warnings (any Linux computer)

The main computer's program always runs inside Docker, a free tool that runs a program inside a sealed box with
everything it needs. (Part B does the same for the vision pipeline.)

1. **Install Docker.** Skip this if `docker compose version` already works.

```bash
sudo apt install -y docker.io docker-compose-v2
sudo usermod -aG docker $USER
```

Then **log out of your computer and log back in**. You only need to do this once.

2. **Make the main computer's settings file.** It holds a password, so it is never shared. These commands make
   one with a random password:

```bash
cd ~/vision-pipeline/hub
cp .env.example .env
sed -i "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(openssl rand -hex 16)/" .env
sed -i "s|^HUB_PUBLIC_URL=.*|HUB_PUBLIC_URL=http://localhost:8100|" .env
```

3. **Start the main computer's program.** The first time, it downloads what it needs (a few minutes).

```bash
docker compose up -d --build
curl http://localhost:8100/health
```

**Done when** it answers `{"status":"ok","database":"ok"}`. If it doesn't answer at first, wait 30 seconds and
run the `curl` line again.

4. **Send pretend warnings.** This script pretends to be a camera computer. It sends a short story: someone up
   high without a harness (it gets worse, then ends), a fire, a crowd that forms and leaves, and a camera that
   stops working. Then it checks what the main computer did with them.

```bash
cd ~/vision-pipeline
.venv/bin/python tools/hub_smoke_test.py
```

**Done when** lines 1, 3, 4 and 6 say `True`, and line 5 says `['fire_smoke', 'health']`. What each line means:

| Line | What it checks |
| --- | --- |
| 1 | All 7 warnings arrived |
| 3 | The 3 warnings about the same person became **one** case, not three |
| 4 | The photo was saved and can be opened |
| 5 | Only the problems that never ended (the fire, the broken camera) are still open |
| 6 | Sending the same warnings twice (as happens when the network drops) doesn't count them twice |

5. **Look at it.** Open `http://localhost:8100/` in a web browser. You see the open cases with their photos. The
   **Close** button marks one as checked by a person.

6. **See what CampNeuron would receive.** This shows the first 5 warnings that were passed on (press Ctrl+C to
   stop):

```bash
cd ~/vision-pipeline/hub
docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 \
  --topic safety.alerts --from-beginning --max-messages 5
```

**Done when:** you see lines that start with `{"rule": ...` and include a `snapshot` link to the photo.

7. **Run the main computer's own checks.** They use a separate practice copy of the records, never the real
   ones:

```bash
cd ~/vision-pipeline
PY=.venv/bin/python tools/run_tests.sh --hub
```

**Done when:** the last line says `passed`, and nowhere says `FAILED`.

To stop the main computer's program: `cd hub && docker compose stop`. To start it again: `docker compose up -d`.

### A3. Run the vision pipeline on a Jetson, with pretend cameras

From here on, work **on the Jetson**. One Jetson does everything: it is the main computer, the pretend helper
AI, 16 pretend cameras (one recorded video, played over and over) and the camera computer.

1. **Check the Jetson.** This only looks; it changes nothing. It must say `L4T 36…` and `DeepStream 7.1` (the
   versions of NVIDIA's software this needs). Lines that say "to do" are fine: the next steps take care of them.

```bash
tools/install_node.sh --check
```

2. **Run the checks and start the main computer** on the Jetson: A1 step 2 (just type `tools/run_tests.sh`), then
   A2 steps 1–3. Then add this line to the main computer's settings, so its live page follows camera `cam08`:

```bash
echo "DEMO_CAMERA=cam08" >> hub/.env && (cd hub && docker compose up -d)
```

3. **Start the pretend helper AI.** Two copies run: a main one and a backup.

```bash
sed "s/VP_USER/$USER/g" deploy/systemd/vp-standin-vlm@.service | sudo tee /etc/systemd/system/vp-standin-vlm@.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now vp-standin-vlm@8001 vp-standin-vlm@8002
```

4. **Start the 16 pretend cameras.** Put the video at `~/Videos/vision-pipeline/test_clip.mp4`. Download the
   free video-sharing program **mediamtx** (the file ending in `linux_arm64` from
   https://github.com/bluenviron/mediamtx/releases) and unpack it into `~/mediamtx`. Then:

```bash
sudo apt install -y ffmpeg
sed "s/VP_USER/$USER/g" deploy/systemd/vp-test-cameras.service | sudo tee /etc/systemd/system/vp-test-cameras.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now vp-test-cameras
```

**Done when** this shows `16`: `pgrep -fc 'rtsp://127.0.0.1:8554/cam'`

5. **Unpack the AI files** into your home folder, after checking the download is not damaged:

```bash
sha256sum -c trt-10.3.0.26.sha256     # must say OK
mkdir -p ~/vision-models && tar -C ~/vision-models -xzf trt-10.3.0.26.tar.gz
```

6. **Write the instructions for the camera computer.** We copy the pilot's file, name the copy `test-01`, and
   point it at this Jetson (`127.0.0.1` means "this same computer"):

```bash
sed -e 's/^node_id: pilot-01/node_id: test-01/' -e 's/192\.168\.0\.117/127.0.0.1/g' \
    hub/configs/pilot-01.yaml > hub/configs/test-01.yaml
```

What each pretend camera looks for:

| Camera | Looks for |
| --- | --- |
| cam01 | movement |
| cam03 | a crowd |
| cam05 | mess, spills |
| cam08 | helmet and vest |
| cam09 | a person lying down |
| cam11 | fire and smoke (asks the helper AI) |
| cam13 | working up high (asks the helper AI) |
| realcam | a real camera in the office. Here it shows as **offline**. That is expected. |

7. **Set up the vision pipeline on the Jetson.** This installs what it needs, prepares the AI for this exact
   Jetson (about **45 minutes** the first time), tells it its name and where the main computer is, and runs the
   checks again:

```bash
tools/install_node.sh --node-id test-01 --hub http://127.0.0.1:8100 --onnx ~/vision-models/trt-10.3.0.26
```

**Done when** it ends with `done: this jetson is set up like the pilot`.

8. **Start it:**

```bash
sudo systemctl start vision-node
journalctl -u vision-node -f        # its messages, live; press Ctrl+C to stop watching
```

**Done when** the messages show `settings from: hub` and then `starting 8 cameras`.

9. **Watch it work.** Open these in a web browser. From another computer, use the Jetson's network address
   instead of `localhost`.

- `http://localhost:8100/` shows open cases with photos. New ones keep coming, because the video repeats and
  shows the same people again and again.
- `http://localhost:8100/demo` shows the camera computer `test-01` as **UP**, and the latest warnings from cam08.

**Done when:** new cases keep appearing, with photos.

### A4. Try to break it

Do these one at a time. Each one shows the system copes with a real-life problem. You will do the same tests
again in Parts B and C; only the commands to **stop** and **start** the vision pipeline change.

| Test | Do this | What should happen |
| --- | --- | --- |
| **Pretend fire** | `echo '{"fire": true, "smoke": true}' > /tmp/standin_vlm.json` | Within a minute, a **fire_smoke** case for cam11 (Kitchen). To undo: `rm /tmp/standin_vlm.json` |
| **Missing harness** | `echo '{"harness": false, "helmet": true, "vest": true, "harness_confidence": "high", "helmet_confidence": "high", "vest_confidence": "high"}' > /tmp/standin_vlm.json` | A **critical** worker_at_height case for cam13 when someone is in the high area. To undo: `rm /tmp/standin_vlm.json` |
| **A camera breaks** | `pkill -f '8554/cam3$'` | Within about 30 seconds, a **camera_offline** warning for cam03. Turn it back on with `tools/bench/start_test_cameras.sh 16`: you get **camera_online**. |
| **Main computer goes down: nothing is lost** | `cd hub && docker compose stop api-dashboard`, wait 2 minutes, then `docker compose start api-dashboard` | No warnings are lost. The vision pipeline keeps them and sends them all once the main computer is back. |
| **The vision pipeline stops** | `sudo systemctl stop vision-node` | After about 2 minutes, the `/demo` page shows it **DOWN** and a **node_down** case appears. Start it again: `sudo systemctl start vision-node` |
| **Change an instruction while it runs** | In `hub/configs/test-01.yaml`, change `min_people: 3` (cam03) to `min_people: 1`, and save | Within a minute, the vision pipeline picks up the change and restarts by itself. An instruction with a mistake is **refused**, and the old ones stay. |

**Before Part B, switch this way of running off**, so two copies never watch the same cameras:

```bash
sudo systemctl disable --now vision-node
```

---

## Part B: put the vision pipeline in Docker

Instead of installing everything on the Jetson, we pack the vision pipeline and everything it needs into one
sealed box, called an **image**. Every Jetson then runs the exact same box. Two files describe it:

- `deploy/docker/Dockerfile.jetson`: the recipe for the box. Building it also runs all 26 checks inside the box;
  if one fails, the box is not made.
- `deploy/docker/compose.node.yaml`: how to start the box: with the Jetson's graphics chip, on the Jetson's
  network, and restarted by itself if it stops.

The version number of the box is in `deploy/docker/.env` (`VERSION=0.10.0`).

You need from Part A: the main computer, the pretend helper AI, the pretend cameras and the `test-01`
instructions (A3 steps 2, 3, 4 and 6), all still running.

### B1. Check the Jetson is ready for Docker

```bash
tools/install_node.sh --check --container
```

It must show `docker compose`, `in the docker group` and `docker default runtime: nvidia`. If the last one is
missing, ask the team lead: Docker must be set up to use the Jetson's graphics chip.

### B2. Put the AI files in place

The box reads the AI files from a fixed folder on the Jetson:

```bash
sudo mkdir -p /var/lib/vision/models
sudo tar -C /var/lib/vision/models -xzf trt-10.3.0.26.tar.gz
```

**Done when** `ls /var/lib/vision/models/trt-10.3.0.26` lists files ending in `.onnx` and `.engine`.

### B3. Build the box and start it

This builds the box (about 15 minutes the first time), runs the checks inside it, tells it its name and where
the main computer is, and starts it:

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

Do the tests from **A4** again. Only these two commands change:

| Test | Do this | What should happen |
| --- | --- | --- |
| **The vision pipeline stops** | `docker compose -f deploy/docker/compose.node.yaml stop` | After about 2 minutes, `/demo` shows it **DOWN** and a **node_down** case appears. Start it again: `docker compose -f deploy/docker/compose.node.yaml up -d`. **Always** start it again: once stopped by hand, it stays stopped, even after the Jetson restarts. |
| **The Jetson restarts** | `sudo reboot`, then wait 3 minutes | The box starts again by itself, and `/demo` shows **UP** |

### B5. Make a new version

When the code changes, make a new box like this:

1. In `deploy/docker/.env`, raise the number, for example `VERSION=0.10.0` to `VERSION=0.10.1`.
2. Save the change in Git (`git commit`).
3. Build, check and start it:

```bash
tools/release.sh --deploy
```

It refuses to build if a check fails, if the code has unsaved changes, or if that version number was already
used. To go back to the old version: put the old number back in `deploy/docker/.env`, then run
`docker compose -f deploy/docker/compose.node.yaml up -d`.

**Before Part C, switch the Docker way off**, so two copies never watch the same cameras:

```bash
docker compose -f deploy/docker/compose.node.yaml down
```

---

## Part C: move the vision pipeline to K3s

**K3s** is a free tool that runs boxes (like the one from Part B) on one or many Jetsons, from one place. It
starts each box on the right Jetson, checks every 30 seconds that it is still working, and restarts it if it
freezes. With many Jetsons, you control all of them from one computer.

Here we try it on **one** Jetson. For a real camp with many Jetsons, follow `docs/guidebook.md` after this.

The file that tells K3s what to run is `deploy/k8s/pilot-02.yaml`. We copy it for this Jetson.

You need from Parts A and B: the main computer, the pretend helper AI, the pretend cameras, the `test-01`
instructions, the AI files in `/var/lib/vision/models`, and the box `local/vision-pipeline:0.10.0` (check with
`docker image ls local/vision-pipeline`).

### C1. Install K3s

```bash
sudo mkdir -p /etc/rancher/k3s
printf 'node-name: %s\ndisable: [traefik, servicelb]\n' "$(hostname)" | sudo tee /etc/rancher/k3s/config.yaml
curl -sfL https://get.k3s.io | INSTALL_K3S_VERSION=v1.37.2+k3s1 sh -
```

**Done when** `sudo kubectl get nodes` shows this Jetson as `Ready`, and `sudo kubectl get runtimeclass` lists
`nvidia` (K3s found the Jetson's graphics chip).

### C2. Give K3s the box

K3s keeps its own store of boxes, separate from Docker's. Copy the box from Part B into it:

```bash
docker save local/vision-pipeline:0.10.0 | sudo k3s ctr images import -
```

**Done when** `sudo k3s ctr images ls | grep vision-pipeline` shows `0.10.0`.

### C3. Write the start file for this Jetson

This copies the pilot's start file and changes it to: this Jetson's name, the name `test-01`, the box you just
gave K3s, and the main computer on this same Jetson:

```bash
sed -e 's#192.168.0.117:5000/vision-pipeline#local/vision-pipeline#' -e 's/pilot-02/test-01/g' \
    -e "s/jetson2/$(hostname)/g" -e 's/192\.168\.0\.117/127.0.0.1/g' \
    deploy/k8s/pilot-02.yaml > deploy/k8s/test-01.yaml
sudo mkdir -p /var/lib/vision/test-01/data      # where it keeps its warnings and photos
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
| **The box is deleted** | `sudo kubectl delete pod -n vision -l node=test-01` | K3s starts a new one by itself within seconds. `sudo kubectl get pods -n vision` shows a new name. |
| **The vision pipeline stops** | `sudo kubectl scale deploy/pipeline-test-01 -n vision --replicas=0` | After about 2 minutes, `/demo` shows it **DOWN** and a **node_down** case appears. Start it again: `sudo kubectl scale deploy/pipeline-test-01 -n vision --replicas=1` |
| **The Jetson restarts** | `sudo reboot`, then wait 5 minutes | K3s starts the box again by itself, and `/demo` shows **UP** |
| **Change an instruction while it runs** | As in A4 | It restarts by itself to use the new instruction. In `sudo kubectl get pods -n vision`, the `RESTARTS` number goes up by 1. That is expected. |

### C6. Switch it off

```bash
sudo kubectl delete -f deploy/k8s/test-01.yaml
```

To remove K3s from this Jetson completely: `/usr/local/bin/k3s-uninstall.sh`

When you're finished with everything, switch off the pretend cameras, the helper AI and the main computer:

```bash
sudo systemctl disable --now vp-test-cameras vp-standin-vlm@8001 vp-standin-vlm@8002
(cd hub && docker compose stop)
```

---

## 5. If something goes wrong

| You see | Do this |
| --- | --- |
| `permission denied` when you run `docker` | You didn't log out and back in after installing Docker (A2, step 1) |
| `set POSTGRES_PASSWORD in hub/.env` | The main computer's settings file is missing or empty. Do A2, step 2 again. |
| `curl: (7) Failed to connect` | The main computer's program isn't running, or is still starting. Wait 30 seconds. If it still fails, see what's wrong with `cd hub && docker compose ps` and `docker compose logs --tail 30 api-dashboard` |
| The main computer keeps restarting, and its messages say `column ... does not exist` | This computer has old records from an earlier version. **On your own test computer only**, wipe them with `cd hub && docker compose down -v` (this deletes everything the main computer saved), then `docker compose up -d`. Never do this on the pilot or at a real camp. |
| `port 8100 already in use` | Another copy is already running. `docker ps` shows which one. |
| A check says `FAIL` | Read its details: the folder is named at the top of the check's output. |
| No cases appear on the Jetson | Check the pretend cameras: `pgrep -fc 'rtsp://127.0.0.1:8554/cam'` must show 16. Then read the vision pipeline's messages (Part A: `journalctl -u vision-node -n 50`; Part B: `docker logs --tail 50 docker-vision-node-1`; Part C: `sudo kubectl logs -n vision deploy/pipeline-test-01 --tail 50`) |
| Two copies are running (every warning arrives twice) | Only one way may run at a time. Switch off the others: see the end of A4 and of B5. |
| Part C: the box stays at `ContainerCreating` or `Pending` | `sudo kubectl describe pod -n vision -l node=test-01` and read the last lines. Usually a missing folder (C3) or a box K3s doesn't have (C2). |
| The Jetson's disk is full | Each rebuild leaves the old 5 GB box behind. Remove old ones with `docker image prune -f` |

Still stuck? Write down what you typed and copy the last 20 lines it printed, then ask.

## 6. Words you will see

| Word | What it means |
| --- | --- |
| Jetson | A small computer made for AI. The camera computers are Jetsons. |
| Vision pipeline | The camera computer's program: it watches the cameras and sends warnings |
| Node | Another name for a camera computer (`pilot-01`, `test-01`, …) |
| Hub | The main computer that collects every warning |
| Alert | A warning |
| Incident | A case: all the warnings about one event, from start to end |
| Plugin / use case | One thing the system looks for, like helmets or fire |
| VLM | The helper AI that answers questions about a photo |
| Stand-in | A pretend version of something, for testing |
| Docker | A tool that runs a program inside a sealed box, with everything it needs |
| Image | The sealed box itself: the program plus everything it needs |
| K3s | A tool that runs boxes on one or many computers and keeps them working |
| Pod | K3s's name for one running box |
| Terminal | The window where you type commands |

## 7. Want to know more?

- [docs/guidebook.md](docs/guidebook.md): setting up a real camp with many Jetsons
- [docs/maintainers.md](docs/maintainers.md): technical notes for the people who build and release the system
