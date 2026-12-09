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
  and sends warnings. It only works on a Jetson. Its code is in the `node/` folder.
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
| `node/` | The camera computer's program |
| `node/video/` | Reads the cameras and looks at each picture |
| `node/plugins/` | One file for each thing it looks for (helmet, fire, …) |
| `node/delivery/` | Saves every warning safely, then sends it to the main computer |
| `node/monitoring/` | Checks the program is working: broken cameras, freezes, memory |
| `node/settings/` | Reads the instructions from the main computer |
| `hub/` | The main computer's program |
| `hub/configs/` | The instructions for each camera computer |
| `tests/` | Checks for the camera computer's program. They run on any computer. |
| `tools/` | Ready-made scripts: run the checks, set up a Jetson, back up the main computer |
| `tools/bench/` | The pretend cameras and the pretend helper AI, for testing |
| `tools/lab/` | Tools for fine-tuning: record what the AI sees, then play it back |
| `config/` | Settings for the AI |
| `parsers/` | Small pieces of code that help read the AI's answers |
| `deploy/` | Instructions for packing up the camera computer's program and starting it |
| `docs/` | More guides: `guidebook.md` (setting up a real camp with many Jetsons) and `maintainers.md` (technical notes) |

---

## 4. How to test it

There are three levels. Do them **in order**. Each one ends with **"Done when"**. Don't move on until that is
true.

| Level | What it shows | What you need | Time |
| --- | --- | --- | --- |
| **1** | The program makes the right decisions | Any computer running Linux | 15 min |
| **2** | The main computer receives, saves and passes on warnings | Any computer running Linux | 20 min |
| **3** | Everything works together, with pretend cameras | A Jetson (ask the team lead which one) | 1–2 hours |

How to use the commands below:

- Open a **terminal** (the window where you type commands).
- The grey boxes are commands. Copy one box, paste it into the terminal, and press Enter.
- Text like `<this>` means: type your own value there.
- Unless a box says otherwise, start in the project folder: `cd ~/vision-pipeline`

### Step 0: download the project

The project is stored on GitHub, a website for sharing code. If it asks you to log in, ask the team lead to give
you access.

```bash
git clone https://github.com/meghap-cpu/Vision_AI_Pipeline.git ~/vision-pipeline
cd ~/vision-pipeline
```

---

### Level 1: run the checks (any Linux computer)

There are 26 checks. Each one gives the program a made-up situation, for example "a person without a helmet for
12 seconds", and checks that it reacts the right way. No cameras are needed.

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

---

### Level 2: start the main computer and send it pretend warnings (any Linux computer)

1. **Install Docker.** Docker is a free tool that runs a program inside a sealed box, with everything it needs.
   Skip this if `docker compose version` already works.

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

---

### Level 3: everything together on a Jetson, with pretend cameras

> **Ask the team lead first** which Jetson to use. **Never use the pilot Jetson (pilot-01) without asking.** It
> runs live tests, and a second copy of the program there would break them.

For this test, one Jetson does everything: it is the main computer, the pretend helper AI, 16 pretend cameras
(one recorded video, played over and over) and the camera computer.

Get these from the team lead first:
- the test video `test_clip.mp4`
- the AI files `trt-10.3.0.26.tar.gz` and `trt-10.3.0.26.sha256` (in the team Drive folder `vision-models`)

1. **Check the Jetson.** This only looks; it changes nothing. It must say `L4T 36…` and `DeepStream 7.1` (the
   versions of NVIDIA's software this needs). Lines that say "to do" are fine: the next steps take care of them.

```bash
tools/install_node.sh --check --container
```

2. **Run the checks** (Level 1, but type just `tools/run_tests.sh`) and **start the main computer** (Level 2,
   steps 2 and 3). Then add this line to its settings, so its live page follows camera `cam08`:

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

5. **Put the AI files in place:**

```bash
sha256sum -c trt-10.3.0.26.sha256     # must say OK (the download is not damaged)
sudo mkdir -p /var/lib/vision/models
sudo tar -C /var/lib/vision/models -xzf trt-10.3.0.26.tar.gz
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

7. **Set up and start the camera computer.** This packs up the program, tells it its name and where the main
   computer is, runs the checks again, and starts it. The first time takes 20–60 minutes.

```bash
tools/install_node.sh --container --node-id test-01 --hub http://127.0.0.1:8100 --start
```

**Done when** it ends with `done: this jetson is set up like the pilot`, and this shows the words
`settings from: hub` and `starting`:

```bash
docker logs docker-vision-node-1 2>&1 | grep -E "settings from|starting"
```

8. **Watch it work.** Open these in a web browser. From another computer, use the Jetson's network address
   instead of `localhost`.

- `http://localhost:8100/` shows open cases with photos. New ones keep coming, because the video repeats and
  shows the same people again and again.
- `http://localhost:8100/demo` shows the camera computer as **UP**, and the latest warnings from cam08.

**Done when:** new cases keep appearing, with photos.

#### Level 3: try to break it

Do these one at a time. Each one shows the system copes with a real-life problem.

| Test | Do this | What should happen |
| --- | --- | --- |
| **Pretend fire** | `echo '{"fire": true, "smoke": true}' > /tmp/standin_vlm.json` | Within a minute, a **fire_smoke** case for cam11 (Kitchen). To undo: `rm /tmp/standin_vlm.json` |
| **Missing harness** | `echo '{"harness": false, "helmet": true, "vest": true, "harness_confidence": "high", "helmet_confidence": "high", "vest_confidence": "high"}' > /tmp/standin_vlm.json` | A **critical** worker_at_height case for cam13 when someone is in the high area. To undo: `rm /tmp/standin_vlm.json` |
| **A camera breaks** | `pkill -f '8554/cam3$'` | Within about 30 seconds, a **camera_offline** warning for cam03. Turn it back on with `tools/bench/start_test_cameras.sh 16`: you get **camera_online**. |
| **Main computer goes down: nothing is lost** | `cd hub && docker compose stop api-dashboard`, wait 2 minutes, then `docker compose start api-dashboard` | No warnings are lost. The camera computer keeps them and sends them all once the main computer is back. |
| **The camera computer stops** | `docker compose -f deploy/docker/compose.node.yaml stop` | After about 2 minutes, the `/demo` page shows it **DOWN** and a **node_down** case appears. Start it again with `docker compose -f deploy/docker/compose.node.yaml up -d`. **Always** start it again: once stopped, it stays stopped, even after a restart of the Jetson. |
| **Change an instruction while it runs** | In `hub/configs/test-01.yaml`, change `min_people: 3` (cam03) to `min_people: 1`, and save | Within a minute, the camera computer picks up the change and restarts by itself. An instruction with a mistake is **refused**, and the old ones stay. |

When you're finished, switch the test off:

```bash
docker compose -f deploy/docker/compose.node.yaml down
sudo systemctl disable --now vp-test-cameras vp-standin-vlm@8001 vp-standin-vlm@8002
(cd hub && docker compose stop)
```

---

## 5. If something goes wrong

| You see | Do this |
| --- | --- |
| `permission denied` when you run `docker` | You didn't log out and back in after installing Docker (Level 2, step 1) |
| `set POSTGRES_PASSWORD in hub/.env` | The main computer's settings file is missing or empty. Do Level 2, step 2 again. |
| `curl: (7) Failed to connect` | The main computer's program isn't running, or is still starting. Wait 30 seconds. If it still fails, see what's wrong with `cd hub && docker compose ps` and `docker compose logs --tail 30 api-dashboard` |
| The main computer keeps restarting, and its messages say `column ... does not exist` | This computer has old records from an earlier version. **On your own test computer only**, wipe them with `cd hub && docker compose down -v` (this deletes everything the main computer saved), then `docker compose up -d`. Never do this on the pilot or at a real camp. |
| `port 8100 already in use` | Another copy is already running. `docker ps` shows which one. |
| A check says `FAIL` | Read its details: the folder is named at the top of the check's output. |
| No cases appear on the Jetson | Check the pretend cameras: `pgrep -fc 'rtsp://127.0.0.1:8554/cam'` must show 16. Then read the camera computer's messages: `docker logs --tail 50 docker-vision-node-1` |
| The Jetson's disk is full | Each rebuild leaves the old 5 GB copy behind. Remove old copies with `docker image prune -f` |

Still stuck? Write down what you typed and copy the last 20 lines it printed, then ask.

## 6. Words you will see

| Word | What it means |
| --- | --- |
| Jetson | A small computer made for AI. The camera computers are Jetsons. |
| Node | Another name for a camera computer (`pilot-01`, `test-01`, …) |
| Hub | The main computer that collects every warning |
| Alert | A warning |
| Incident | A case: all the warnings about one event, from start to end |
| Plugin / use case | One thing the system looks for, like helmets or fire |
| VLM | The helper AI that answers questions about a photo |
| Stand-in | A pretend version of something, for testing |
| Docker | A tool that runs a program inside a sealed box, with everything it needs |
| Terminal | The window where you type commands |

## 7. Want to know more?

- [docs/guidebook.md](docs/guidebook.md): setting up a real camp with many Jetsons
- [docs/maintainers.md](docs/maintainers.md): technical notes for the people who build and release the system
