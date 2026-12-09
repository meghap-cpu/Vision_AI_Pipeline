# M10 test plan: how to run the vision platform on the jetsons

Draft, 23 Nov 2026. Starts after the review closes (daily check, 24 Nov).

## The question

On each jetson, which way of running the node is best for ~100 cams on ~7 edge jetsons, unattended for days?

| | Setup | Status |
|---|---|---|
| A | Bare + systemd (`deploy/systemd/vision-node.service`) | ran until Day 13, now off |
| B | One container per jetson, docker compose (`deploy/docker/compose.node.yaml`) | **runs the pilot today** |
| C | Split containers (video pipeline / rules / delivery) | not built, needs code changes |
| K | B under Kubernetes (K3s) | not started |

C is only worth building if A, B or K show a problem that splitting would fix (e.g. a rules crash taking down video). Until then it stays on paper.

## What "best" means

Same load for every setup: 16 test cams, normal settings, then the PPE stress (`tools/bench/stress_ppe.sh 10 0`), MAXN.

| Measure | How | Good enough |
|---|---|---|
| Cams at target fps | health report, `stress_ppe.sh` | all 16, 0 slow |
| Alert delay p50 / p95 | `stress_ppe.sh` summary | ≤ 1.6 / 2.3 sec (today, B at MAXN: 1.53 / 2.16) |
| Memory over days | `tools/bench/ctr_memlog.sh` (B, K), `rss_watch.sh` (A) | flat (B: +34 MB/day over 66 hrs; A grew 0.5-1.6 GB/day) |
| Nothing lost | `net_drill.sh 120`, `disk_drill.sh`, hub down 10 min | 0 lost, backlog sent critical first |
| Recovery: crash | kill the main process | back at target fps in ≤ 60 sec |
| Recovery: reboot | `sudo reboot` | back at target, unattended, ≤ 3 min |
| Recovery: settings change | save `hub/configs/pilot-01.yaml` | new settings live in ≤ 60 sec, no backoff |
| Rollout | new image to every jetson | one command, one jetson at a time, old one back if it fails |
| Overhead | RAM, CPU, disk used by the runner itself | K3s ≤ ~1 GB RAM, ≤ 5% CPU |
| Effort | steps to add a new jetson | written down, ≤ 30 min |

## Before we start (blockers)

1. **Disk.** K3s keeps its own image store (containerd), separate from docker's. The node image is 5.4 GB; the pilot has 4.2 GB free. Needs the NVMe SSD, or `~/miniforge3` (5.4 GB) removed, or docker removed after the switch.
2. **Jetsons.** K1-K2 run on .139 alone. K3 needs .154 (busy with a colleague) and .119 (hung, and it is the VLM).
3. **Image registry.** 7 jetsons pulling a 5.4 GB image: a small registry on the hub jetson, or `k3s ctr images import` per jetson for the test.

## Things K3s will change (check each)

| Today (compose) | Under K3s | Risk |
|---|---|---|
| `runtime: nvidia` | RuntimeClass `nvidia` (K3s adds the NVIDIA runtime to containerd when it finds it; create the RuntimeClass if it is missing) | GPU not visible in the pod: check `nvidia-smi`/`tegrastats` and DeepStream start |
| `network_mode: host` | `hostNetwork: true` | none expected: cams, hub, VLM reached as now |
| `restart: unless-stopped`; settings change = exit 3 | `restartPolicy: Always` | **every exit counts as a crash**: after a few settings changes K3s waits up to 5 min (CrashLoopBackOff). Fix before K1: restart inside the pod instead of exiting |
| `../data`, models on the host | `hostPath` volumes, pod pinned to its jetson | outbox and engines are per jetson: the pod must never move |
| `config/bootstrap.yaml` (who this jetson is) | one ConfigMap per jetson | wrong identity = two nodes as one |
| no health check | liveness probe | the node has no HTTP endpoint: add a heartbeat file the main loop touches (exec probe), or a tiny `/health` |
| hub `/health` | liveness + readiness probe | ready |
| postgres volume | StatefulSet, `local-path` volume on the hub jetson | data stays on one jetson, like today |
| `jetson_clocks` at boot | stays on the host (systemd) | not K3s's job |
| `shm_size: 1gb` | `emptyDir` with `medium: Memory`, 1 Gi | forgotten = DeepStream fails at start |
| `docker image prune` | K3s removes unused images when the disk is ~85% full | check it, on a 57 GB eMMC |

## Steps

**Step 0. Baseline (B, .139).** Mostly done: capacity, memory, drills. Missing: reboot and crash recovery times, rollout time. *Done when* the table above has B's numbers.

**Step 1. A for comparison (bare, .139).** One day: normal load + PPE stress + memory. *Done when* A's numbers are in, or we agree A's memory growth already rules it out (then skip).

**Step 2. Code ready for K3s.** Settings change without exiting; heartbeat for the liveness probe; image tag per version (not only `:jetson`). Tests first, as always. *Done when* B still passes everything with the new code.

**Step 3. K1: K3s on .139, node only.** Hub stays in compose. Node as a pod: GPU, hostNetwork, hostPath, ConfigMap, probe. *Done when* all 16 cams are at target and every row of the table passes, including reboot and settings change.

**Step 4. K2: hub on K3s too (.139).** api-dashboard Deployment, postgres StatefulSet, test Kafka. *Done when* the drills pass and nothing is lost across a hub pod restart.

**Step 5. K3: 3 jetsons.** One K3s server (the hub jetson), agents on the edge jetsons, VLM pinned to its own. Rollout one jetson at a time. Failover (a node down, the spare takes its cams) is already done by the hub: check it still works with pods. *Done when* a new image reaches all jetsons in one command and a jetson off for 10 min loses nothing.

**Step 6. Decide.** A short table A / B / K with the numbers, and a recommendation for production.

## What we are not testing

- Kubernetes moving the node between jetsons (cams, outbox and engines are per jetson; failover stays in the hub)
- GPU sharing between pods (one node pod per jetson uses the whole GPU)
- Autoscaling
