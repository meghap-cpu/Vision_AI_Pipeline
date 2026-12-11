# Guidebook: setting up the camera safety system

Dec 4, 2026 · @Megha PS

## How to use this guide

- Do the steps **in order**. Do not skip any.
- Grey boxes are commands. Copy them exactly, paste them, press Enter.
- Text like `<this>` means: put in your own value.
- Each step ends with **Done when**. Move on only when that is true.

## What you need

| Thing | Details |
| --- | --- |
| Your Jetsons (small AI computers), 2 or more | Same model and same system version on all |
| A laptop | On the same network. You work from here. |
| The network | Router address (`<router-address>`), a list of free addresses from IT, and the Wi-Fi name if the Jetsons use Wi-Fi. The Jetsons must reach each other on ports 6443 (TCP), 8472 (UDP) and 10250 (TCP): ask IT to allow them if there is a firewall between them. |
| The cameras | Address, user name and password of each. Use a view-only camera user. |
| The project files | From the team's Git (shared code folder) |
| Passwords | For each Jetson. Never write them in chat or files. |

## Step 0: Plan your machines

**Why:** you decide once which Jetson does what. Every later step uses this plan.

**Do this:**

1. Pick **one boss**. Choose the Jetson with the biggest disk, on a network cable if you can, in a safe place. The boss collects all alerts, stores the program, and manages the others.
2. All other Jetsons are **workers**. Each worker runs one camera program and watches **at most 8 cameras**.
3. Put the workers in **pairs**. Each one is its partner's spare: if one breaks, the partner takes its cameras (8 + 8 = 16, the most one Jetson can carry). Odd number of workers? The boss is the spare for the last one.
4. Give every Jetson a name and a fixed address, and every worker a program name. Fill in a table like this example for 5 Jetsons:

| Name | Address | Role | Program name | Spare | Cameras |
| --- | --- | --- | --- | --- | --- |
| jetson1 | 192.168.0.101 | boss | – | – | – |
| jetson2 | 192.168.0.102 | worker | pilot-01 | pilot-02 | up to 8 |
| jetson3 | 192.168.0.103 | worker | pilot-02 | pilot-01 | up to 8 |
| jetson4 | 192.168.0.104 | worker | pilot-03 | pilot-04 | up to 8 |
| jetson5 | 192.168.0.105 | worker | pilot-04 | pilot-03 | up to 8 |

5. Save your table in Git as `cluster-plan.md`. Everyone works from it.
6. Check all Jetsons run the same system version. Type this on each; the line must match:

```bash
head -1 /etc/nv_tegra_release
```

In the steps below, use the values from your table: `<boss>` and `<boss-address>` for the boss, `<worker>` and `<worker-address>` for a worker, `<program>` for its program name, `<name>` and `<address>` for any Jetson.

**Done when:** `cluster-plan.md` is in Git and every Jetson shows the same version line.

## Step 1: Get each Jetson ready

**Why:** each Jetson needs its name, an address that never changes, and Wi-Fi that does not fall asleep.

**Do this** on the laptop, once for each Jetson. The Jetson starts with an address the router gave it (`<current-address>`); you log in with that first, then change it to the fixed `<address>` from your plan. To find `<current-address>`, type `hostname -I` on the Jetson's own screen.

1. Make a login key, so you do not type passwords every time. Press Enter at every question. `ssh-keygen` is once per laptop; `ssh-copy-id` is once per Jetson.

```bash
ssh-keygen -t ed25519
ssh-copy-id <user>@<current-address>
```

2. Save a short name for the Jetson. Add these lines to the file `~/.ssh/config` on the laptop (for now with the current address):

```
Host <name>
    HostName <current-address>
    User <user>
```

3. Give the Jetson its name (small letters only):

```bash
ssh -t <name> "sudo hostnamectl set-hostname <name> && sudo sed -i 's/^127.0.1.1.*/127.0.1.1\t<name>/' /etc/hosts"
```

4. Fix its address, so it never changes. First check nobody uses the new one: `ping -c 2 <address>` must fail. Then log in (`ssh <name>`) and find the name of the network connection the Jetson uses:

```bash
nmcli -t -f NAME,TYPE connection show --active
```

Wi-Fi shows the Wi-Fi name (type `802-11-wireless`). A network cable usually shows `Wired connection 1` (type `802-3-ethernet`). Ignore lines of type `bridge` or `loopback`. Use that name as `<connection>`, on the Jetson:

```bash
sudo nmcli connection modify '<connection>' ipv4.method manual ipv4.addresses <address>/24 ipv4.gateway <router-address> ipv4.dns <router-address>
sudo systemd-run --on-active=3 nmcli connection up '<connection>'
```

The login stops after a few seconds: the Jetson has moved to its new address. On the laptop, change `HostName <current-address>` to `HostName <address>` in `~/.ssh/config`, then log in again with `ssh <name>`.

5. **Wi-Fi only** (skip this on a network cable): stop the Wi-Fi from sleeping. On the Jetson:

```bash
sudo nmcli connection modify '<connection>' 802-11-wireless.powersave 2
sudo iw dev wlP1p1s0 set power_save off
```

6. Make the Jetson run at full speed and start Docker (the tool that runs the program) by itself:

```bash
sudo jetson_clocks
sudo systemctl enable docker
```

7. `jetson_clocks` stops at a reboot. To run it at every start, send the project's service file from the laptop, in the project folder:

```bash
scp deploy/systemd/jetson-clocks.service <name>:/tmp/
ssh -t <name> 'sudo install -m 644 /tmp/jetson-clocks.service /etc/systemd/system/ && sudo systemctl enable jetson-clocks'
```

**Done when:** `ssh <name> hostname` shows `<name>` without asking for a password, for every Jetson, and `ssh <name> systemctl is-enabled jetson-clocks` shows `enabled`.

## Step 2: Put the files on each Jetson

**Why:** the program is the same everywhere. Each Jetson keeps the AI model files in a fixed folder.

**Do this:**

1. Make the program (once, on one Jetson; the boss is fine). It is built from the Git by the project's release tool, [tools/release.sh](../tools/release.sh), and is called `local/vision-pipeline:<version>`. The version comes from the line `VERSION=` in `deploy/docker/.env` (now `0.10.0`).

```bash
git clone <git-address> ~/vision-pipeline     # if the project is not there yet
cd ~/vision-pipeline && tools/release.sh
```

It runs every test first and stops if one fails. It also stops if that version was already made: then the program is already on the Jetson that made it (`docker image ls local/vision-pipeline` shows it), or, for a changed program, raise `VERSION` in `deploy/docker/.env`, save it in Git and run it again. Use the Jetson where you made it in step 3.
2. Copy the AI model files to every worker, and to the boss if it is a spare. They are not in Git (too big). Download `trt-10.3.0.26.tar.gz` and `trt-10.3.0.26.sha256` from the team's Drive folder `vision-models` to the laptop, then send and unpack them on each Jetson. These files only work on Jetsons with the same system version as in step 0.

```bash
sha256sum -c trt-10.3.0.26.sha256     # must say OK; if not, download again
scp trt-10.3.0.26.tar.gz <name>:~/
ssh -t <name> 'sudo mkdir -p /var/lib/vision/models && sudo tar -C /var/lib/vision/models -xzf ~/trt-10.3.0.26.tar.gz && rm ~/trt-10.3.0.26.tar.gz'
```

**Done when:** this shows the same list of files on every Jetson that got them:

```bash
ls /var/lib/vision/models/trt-10.3.0.26
```

## Step 3: Set up the program store on the boss

**Why:** every Jetson downloads the program from one place, so they all run the same version.

**Do this:**

1. Start the store on the boss:

```bash
ssh -t <boss> 'sudo docker run -d --name registry --restart=always -p 5000:5000 -v /var/lib/registry:/var/lib/registry registry:2.8.3'
```

2. On the Jetson where you made the program, allow it to send to the store, in its Docker settings file `/etc/docker/daemon.json` (`sudo nano /etc/docker/daemon.json`):

- The file already has settings in it (usual on a Jetson): add this line right after the first `{`, keeping everything else. The comma at the end is needed.

```
"insecure-registries": ["<boss-address>:5000"],
```

- The file is empty or missing: write the whole file as this (no comma):

```
{ "insecure-registries": ["<boss-address>:5000"] }
```

Check the file: `sudo python3 -m json.tool /etc/docker/daemon.json` must print it back with no error. Then run `sudo systemctl reload docker`. (Use `reload`, never `restart`: restart stops live cameras.)

3. Put the program into the store, from that Jetson:

```bash
docker tag local/vision-pipeline:0.10.0 <boss-address>:5000/vision-pipeline:0.10.0
docker push <boss-address>:5000/vision-pipeline:0.10.0
```

Never reuse a version number. A changed program always gets a new one.

**Done when:** this shows `0.10.0`:

```bash
curl -s http://<boss-address>:5000/v2/vision-pipeline/tags/list
```

## Step 4: Set up the hub on the boss

**Why:** the hub collects every alert and photo and shows them on screen. It sits on the boss, so it keeps working if a worker breaks.

**Do this**, on the boss:

1. Get the project from Git:

```bash
git clone <git-address> ~/vision-pipeline
```

2. Get the hub's settings file `hub/.env` from the team lead and put it in `~/vision-pipeline/hub/`. It holds a password, so it is never in Git. (Starting a brand-new hub with no old data? Make it from the template instead: `cp hub/.env.example hub/.env`, then fill in the lines it marks as required.) Set its address line, then lock the file:

```bash
grep HUB_PUBLIC_URL ~/vision-pipeline/hub/.env     # must show http://<boss-address>:8100
chmod 600 ~/vision-pipeline/hub/.env
```

3. Start the hub:

```bash
cd ~/vision-pipeline/hub && docker compose up -d --build
```

4. Start the test helpers (stand-ins for the big AI checker). The first line copies the service file into place with your own user name in it:

```bash
sed "s/VP_USER/$USER/g" ~/vision-pipeline/deploy/systemd/vp-standin-vlm@.service | sudo tee /etc/systemd/system/vp-standin-vlm@.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now vp-standin-vlm@8001 vp-standin-vlm@8002
```

5. Turn on the nightly backup. Make the folder, make a first backup, test that it restores, then set it to run every night at 03:15:

```bash
sudo install -d -o $USER -g $USER /var/lib/vision-hub/backups
~/vision-pipeline/tools/hub_backup.sh
~/vision-pipeline/tools/hub_backup.sh --restore-test
(crontab -l 2>/dev/null; echo "15 3 * * * $HOME/vision-pipeline/tools/hub_backup.sh >> /var/lib/vision-hub/backups/backup.log 2>&1") | crontab -
```

Moving an old hub that already has alerts? Back it up and restore it on the new boss first.

**Done when:**

- `curl http://<boss-address>:8100/health` shows `"status":"ok"`.
- `systemctl is-active vp-standin-vlm@8001 vp-standin-vlm@8002` shows `active` twice.
- The first backup ends with a line saying `ok`, and the backup test says `restore test passed`.

## Step 5: Join the Jetsons into one team

**Why:** the boss manages all workers, so you control everything from one place. The tool for this is called K3s.

**Do this:**

1. On the **boss**, write the file `/etc/rancher/k3s/config.yaml`:

```yaml
node-name: <boss>
node-ip: <boss-address>
disable: [traefik, servicelb]
secrets-encryption: true
```

Then install:

```bash
curl -sfL https://get.k3s.io | INSTALL_K3S_VERSION=v1.37.2+k3s1 sh -
```

2. On the **boss**, tell K3s where the program store is. Write `/etc/rancher/k3s/registries.yaml`, then restart:

```yaml
mirrors:
  "<boss-address>:5000":
    endpoint: ["http://<boss-address>:5000"]
```

```bash
sudo systemctl restart k3s
```

3. Show the join key on the boss. Look at it on screen only. Never paste it in chat or files.

```bash
sudo cat /var/lib/rancher/k3s/server/node-token
```

4. On **each worker**, join the team. Paste the key when asked (it stays hidden).

```bash
sudo mkdir -p /etc/rancher/k3s
printf 'mirrors:\n  "<boss-address>:5000":\n    endpoint: ["http://<boss-address>:5000"]\n' | sudo tee /etc/rancher/k3s/registries.yaml >/dev/null
read -rsp "Join key: " T; echo
printf "server: https://<boss-address>:6443\ntoken: %s\nnode-name: <worker>\nnode-ip: <worker-address>\n" "$T" | sudo tee /etc/rancher/k3s/config.yaml >/dev/null; unset T
sudo chmod 600 /etc/rancher/k3s/config.yaml
curl -sfL https://get.k3s.io | INSTALL_K3S_VERSION=v1.37.2+k3s1 INSTALL_K3S_EXEC="agent" sh -
```

The word `agent` at the end matters. Without it, the worker tries to become a second boss.

5. Let the boss and the laptop give orders. K3s keeps its access file at `/etc/rancher/k3s/k3s.yaml` on the boss. It works like a master key: keep it only in `~/.kube/config`, never in chat or Git.

On the **boss**:

```bash
mkdir -p ~/.kube && sudo cat /etc/rancher/k3s/k3s.yaml > ~/.kube/config && chmod 600 ~/.kube/config
echo 'export KUBECONFIG=$HOME/.kube/config' >> ~/.bashrc
```

On the **laptop**, first install `kubectl` (see https://kubernetes.io/docs/tasks/tools/), then copy the file and point it at the boss instead of `127.0.0.1`:

```bash
mkdir -p ~/.kube && scp <boss>:.kube/config ~/.kube/config && chmod 600 ~/.kube/config
sed -i 's/127.0.0.1/<boss-address>/' ~/.kube/config
```

**Done when:** the first command shows every Jetson as `Ready`, each with its correct address, on the boss and on the laptop, and the second lists `nvidia` (K3s found the Jetsons' graphics chip, which the camera program needs):

```bash
kubectl get nodes -o wide
kubectl get runtimeclass
```

A worker that never shows up, or stays `NotReady`: on that worker, read `sudo journalctl -u k3s-agent -n 50`. The usual cause is a wrong join key, a wrong `<boss-address>`, or a firewall blocking the ports listed in "What you need".

## Step 6: Write the camera settings for each worker

**Why:** the hub tells each camera program which cameras to watch. These settings live in Git.

**Do this**, for each worker, on the laptop in the project folder:

0. **Only for a test bench without real cameras:** start 16 fake cameras on the worker. Never do this on a production worker. The worker needs `ffmpeg`, the `mediamtx` program in `~/mediamtx`, and the test video `~/Videos/vision-pipeline/test_clip.mp4` (ask the team lead). Then, on the worker:

```bash
git clone <git-address> ~/vision-pipeline     # if the project is not there yet
sed "s/VP_USER/$USER/g" ~/vision-pipeline/deploy/systemd/vp-test-cameras.service | sudo tee /etc/systemd/system/vp-test-cameras.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now vp-test-cameras
```

The fake cameras are `rtsp://127.0.0.1:8554/cam0` to `cam15`. Check them in point 1 like real ones.

1. Check each camera answers. On the worker, paste the full camera address when asked (it stays hidden), as one line, no quote marks:

```bash
read -rsp "Camera address: " U; echo; timeout 30 gst-launch-1.0 -q rtspsrc location="$U" protocols=tcp ! fakesink num-buffers=100; echo "result: $?"
```

`result: 0` means it works. `Unauthorized` means the user name or password is wrong.

2. Copy `hub/configs/pilot-01.yaml` to `hub/configs/<program>.yaml`. Then change **every** line below. Anything not listed stays as it is.

| Line in the file | Change it to |
| --- | --- |
| `node_id: pilot-01` | `node_id: <program>` (exactly the program name) |
| `cameras:` → each `- id:` | Your cameras: at most 8, each with a name no other program uses |
| `cameras:` → each `uri:` | That camera's full address (`rtsp://...`) |
| `cameras:` → each `use_cases:` | What to watch on that camera, or `{}` for nothing |
| `models:` → each `cameras:` list | Only your camera names (a name that is not in your `cameras:` fails the check) |
| `rules:` → each `- camera:` | Only your camera names, and an `instance:` name for the place |
| `vlm:` → `url:` | `http://<boss-address>:8001/v1` |
| `vlm:` → `backup_url:` | `http://<boss-address>:8002/v1` |
| `hub:` → `url:` | `http://<boss-address>:8100` |

The copy still says `192.168.0.117` in the `vlm:` and `hub:` lines. That is the old boss. If you leave it, the program sends its alerts to the wrong machine.
3. Check the file:

```bash
docker run --rm -v $PWD/hub/configs/<program>.yaml:/tmp/p.yaml:ro <boss-address>:5000/vision-pipeline:0.10.0 python3 -c "from node.settings.settings import load; s = load('/tmp/p.yaml'); print('VALID:', len(s.cameras), 'cameras')"
```

It must say `VALID:` and your number of cameras. If it lists problems, stop.

4. Add the program to `hub/configs/failover.yaml`: copy an existing entry and change the name, its spare (the partner from your plan) and the worker's address.
5. Save both files in Git, then send them to the hub:

```bash
scp hub/configs/*.yaml <boss>:~/vision-pipeline/hub/configs/
```

**Done when:** every program has a settings file that says `VALID` and an entry in `failover.yaml`.

## Step 7: Start the camera program on each worker

**Why:** this is the program that watches the cameras and sends alerts.

**Do this**, for each worker:

1. **Build the AI engines on the worker.** Step 2 copied only the general model files (`.onnx`). Each Jetson must turn them into its own **engines** (`.engine` files), and the program cannot start without them: K3s would stop it after 10 minutes and try again, forever. This takes about **45 minutes** per worker the first time. The workers can all do it at the same time. Also do it on the boss if it is a spare (step 0).

   a. Let the worker's Docker download from the program store: edit `/etc/docker/daemon.json` on the worker exactly as in step 3, point 2.

   b. On the worker, get the project, at the same version as the program (`0.10.0` below):

```bash
git clone <git-address> ~/vision-pipeline     # if the project is not there yet
cd ~/vision-pipeline && git pull
grep VERSION deploy/docker/.env               # must show the version you put in the store (step 3)
```

   c. Download the program from the store, then build the engines. `--container` without `--start` builds the engines and checks the worker, but starts nothing: K3s starts the program in point 4.

```bash
docker pull <boss-address>:5000/vision-pipeline:0.10.0
docker tag <boss-address>:5000/vision-pipeline:0.10.0 local/vision-pipeline:0.10.0
tools/install_node.sh --container --node-id <program> --hub http://<boss-address>:8100
```

   Done when it ends with `done: this jetson is set up like the pilot`, and this lists 4 files ending in `.engine`: `ls /var/lib/vision/models/trt-10.3.0.26/*.engine`. If it says `docker's default runtime is not nvidia`, ask the team lead. If an engine fails to build, see the README, section 5.

2. Make the program's own folder on the worker (never share another program's folder):

```bash
ssh -t <worker> 'sudo mkdir -p /var/lib/vision/<program>/data'
```

3. Make its start file from the ready-made one. This command changes the program name, the Jetson name and the boss address for you:

```bash
sed -e 's/pilot-02/<program>/g' -e 's/jetson2/<worker>/g' -e 's/192.168.0.117/<boss-address>/g' deploy/k8s/pilot-02.yaml > deploy/k8s/<program>.yaml
```

Save the new file in Git.

4. Start it:

```bash
kubectl apply -f deploy/k8s/<program>.yaml
kubectl rollout status deploy/pipeline-<program> -n vision --timeout=300s
```

**Done when:** this shows `settings from: hub` and `starting` with your number of cameras:

```bash
kubectl logs -n vision deploy/pipeline-<program> | grep -E "settings from|starting"
```

## Step 8: Turn on the live screen

**Why:** a simple web page shows, live, which program watches the main camera, and its latest alerts with photos.

**Do this:**

1. The page comes with the hub (step 4). To choose which camera the green bar follows, set `DEMO_CAMERA=<camera-name>` in `hub/.env` on the boss, then run `docker compose up -d` in `~/vision-pipeline/hub`.
2. On the laptop, open this in a web browser:

```
http://<boss-address>:8100/demo
```

**Done when:** there is one box per camera program, all **UP**, and the green bar says the camera is watched.

## Step 9: Test it: unplug a worker

**Why:** to prove that when a worker breaks, its partner takes over by itself.

Work only from the **laptop**. Never unplug the boss: it has no spare.

**Do this**, for each pair of workers:

1. Open the live screen. All boxes must say **UP**.
2. Pull the **power cable** of one worker. Write down the time.
3. Wait about **3 minutes**. Its box turns **DOWN** (red). Its cameras are now watched by its partner.
4. Someone stands in front of one of its cameras without a helmet for 10 seconds. Use a camera that has the helmet rule: in that worker's settings file (`hub/configs/<program>.yaml`), it is listed under the rule `Helmet Compliance`. Other cameras give no helmet alert. A new alert appears, from the **partner**.
5. Plug the worker back in. Wait a few minutes. Its box turns **UP** again and it takes its cameras back by itself.

**Done when:** every pair passed. Take a screenshot before, during and after.

## Later: a new version, a new worker, a worker leaving

### Put out a new version of the program

1. Make it and put it in the store, on the Jetson that made the first one: raise `VERSION` in `deploy/docker/.env` (for example `0.10.0` to `0.10.1`), save it in Git, run `tools/release.sh`, then tag and push it as in step 3, point 3, with the new number.
2. Update **one worker first**, then watch it for a day before the others. On that worker, download the new version as in step 7, point 1c (pull, tag, `install_node.sh`), with the new number. It only builds engines if the new version needs new ones.
3. On the laptop, change the version in its start file, then apply it:

```bash
sed -i 's#vision-pipeline:0.10.0#vision-pipeline:0.10.1#' deploy/k8s/<program>.yaml
kubectl apply -f deploy/k8s/<program>.yaml
kubectl rollout status deploy/pipeline-<program> -n vision --timeout=900s
```

While it restarts, its alerts wait on the worker; nothing is lost. To go back: `kubectl rollout undo deploy/pipeline-<program> -n vision`. Save the changed start file in Git. More about versions: [deployment.md](deployment.md), "Versions and releases".

### Add a worker

Add it to your plan (`cluster-plan.md`) with a partner, then do, for that Jetson only: step 1, step 2 point 2, step 5 point 4, step 6 and step 7. Then test the new pair as in step 9.

### Take a worker out

1. Its cameras need a new home first. Move them to another worker's settings file (at most 8 per worker), and give its partner a new partner in `hub/configs/failover.yaml`. Send the files to the hub (step 6, point 5).
2. On the laptop, stop its program and remove the Jetson from the team:

```bash
kubectl delete -f deploy/k8s/<program>.yaml
kubectl delete node <worker>
```

3. On the worker, remove K3s. On a worker it is `k3s-agent-uninstall.sh`. (`k3s-uninstall.sh` is only on the boss: never run it there unless you mean to remove the whole team.)

```bash
ssh -t <worker> 'sudo /usr/local/bin/k3s-agent-uninstall.sh'
```

4. Remove its start file from Git (`git rm deploy/k8s/<program>.yaml`) and update `cluster-plan.md`.

## Every day

Open the live screen: `http://<boss-address>:8100/demo`.

- [ ] All boxes say **UP**.
- [ ] The green bar says the camera is watched.
- [ ] New alerts keep appearing.

Once a week, check last night's backup worked. The last line must say `ok`:

```bash
ssh <boss> 'tail -1 /var/lib/vision-hub/backups/backup.log'
```

## If something goes wrong

| You see | Do this |
| --- | --- |
| A box says **DOWN** | Check that Jetson has power and network. If a worker is down, its partner takes over within \~3 minutes. |
| The bar is **red**: camera not watched | Check the camera has power and network. Then check its address answers (step 6, point 1). |
| The page does not open | The boss may be off or off the network. Check its power. |
| No new alerts for a long time | Stand in front of a camera without a helmet. Still nothing? Read that worker's log: `kubectl logs -n vision deploy/pipeline-<program> --tail 50` |
| A new version broke something | Go back to the version before: `kubectl rollout undo deploy/pipeline-<program> -n vision` |
| A setting broke something | Put the old file back from Git (`git checkout hub/configs/<program>.yaml`) and send it to the hub again (step 6, point 5) |
| Backup line does not say `ok` | Read the whole log: `ssh <boss> 'tail -20 /var/lib/vision-hub/backups/backup.log'`. Check the boss's disk is not full: `ssh <boss> df -h /` |
| The program keeps restarting (`kubectl get pods -n vision` shows `CrashLoopBackOff` or a rising `RESTARTS`) | Read why it stopped last time: `kubectl logs -n vision deploy/pipeline-<program> --previous --tail 30`. `engine missing` means the engines were never built on that worker: do step 7, point 1. |
| The program stays `Pending` or `ContainerCreating` | `kubectl describe pod -n vision -l node=<program>` and read the last lines. Usually the folder from step 7, point 2 is missing, or `nvidia` is missing from `kubectl get runtimeclass`. |
| `ErrImagePull` or `ImagePullBackOff` | The worker cannot download the program. Check the store has that version (step 3, Done when) and the worker's `/etc/rancher/k3s/registries.yaml` (step 5, point 4). |
| A worker is `NotReady` | On that worker: `sudo journalctl -u k3s-agent -n 50`. Check its network and the ports in "What you need". |

## What is in Git and what is not

Git holds everything you need to rebuild, except secrets and big files.

| Thing | Where it lives |
| --- | --- |
| Program and hub code | Git |
| Camera settings (`hub/configs/`) | Git |
| Start files (`deploy/k8s/`) | Git |
| Backup tool (`tools/hub_backup.sh`) | Git |
| Your plan (`cluster-plan.md`) | Git |
| Hub password file `hub/.env` | Not in Git. Ask the team lead. |
| AI model files | Not in Git. Team Drive folder vision-models (step 2). |
| The made program | Not in Git. In the program store; remake it from Git. |
| Each Jetson's own settings (name, address, K3s, Docker) | Not in Git. Made by steps 1, 3 and 5. |
| Alerts, photos and backups | Not in Git. On the boss. |

Changed a machine by hand? Put the change in Git or in this guide the same day.

## Golden rules

1. **Look before you type.** The start of the line shows which computer you are on.
2. **One command box at a time.** Never paste a whole page at once.
3. **Passwords stay secret.** Jetson passwords and join keys never go in Git or chat. Type them only when the screen asks. Camera passwords may stay in the camera settings files (`hub/configs/`) for now, but only for a view-only camera user.
4. **Never edit live files directly.** Change the copy in Git, check it, then send it.
5. **Check before you change.** Every settings file must pass its check first (step 6, point 3).
6. **All Jetsons the same.** Same model, same system version.
7. **Addresses never change.** Every Jetson keeps the address in the plan (cluster-plan.md).
8. **Keep old things for a week.** Delete old data only once the new setup has worked for 7 days.
9. **Write down what broke.** Add it to this guide, so nobody hits it twice.

## Words you will see

| Word | Meaning |
| --- | --- |
| Boss | The one Jetson that collects alerts, stores the program and manages the others |
| Worker | A Jetson that watches cameras |
| Partner (spare) | The worker that takes your cameras if you break |
| Jetson | A small computer made for AI |
| Terminal | The window where you type commands |
| Command | A line you type and run with Enter |
| Camera program | The software that watches cameras and makes alerts |
| pilot-01, pilot-02, … | The names of the camera programs, one per worker |
| Hub | The main server: collects alerts and photos |
| Program store | The place every Jetson downloads the program from |
| K3s | The tool that lets one Jetson manage the others |
| Git | The team's shared folder of code and settings, with history |
| Address | A machine's number on the network, like 192.168.0.117 |
| Backup takes over | When one Jetson breaks, another watches its cameras |
