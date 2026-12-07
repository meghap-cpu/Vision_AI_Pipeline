# Cluster plan

Which Jetson does what. Every step in [docs/guidebook.md](docs/guidebook.md) uses this table (step 0).
Changed a machine? Update this file the same day.

| Name | Address | Role | Program name | Spare | Cameras |
| --- | --- | --- | --- | --- | --- |
| jetson2 | 192.168.0.117 | boss: hub, program store, and a camera program (K3s) | pilot-02 | pilot-01 | 8 |
| jetson3 | 192.168.0.140 | worker (K3s since 2026-12-07) | pilot-01 | pilot-02 | 8 |
| jetson4 | 192.168.0.191 (not fixed yet) | joined to K3s but cordoned: older system version, needs a fresh install | – | – | – |

- **Both camera programs run in K3s**, started from `k8s/pilot-01.yaml` and `k8s/pilot-02.yaml`. pilot-01 moved from docker compose on 2026-12-07 (29 s unwatched); going back is in `HANDOFF.md`, "Going back to Docker".

- **pilot-02 on jetson2 is pilot-01's spare**, and pilot-01 is pilot-02's. There is only one worker, so the boss is its partner (guidebook step 0, point 3). Same pairs as `hub/configs/failover.yaml`.
- **jetson2 is the boss, so it has no spare for the hub or the program store.** Never unplug it in a test (guidebook step 9).
- **jetson4:** joined K3s with JetPack 5 (Ubuntu 20.04), while jetson2 and jetson3 run JetPack 6, so it is cordoned (`kubectl cordon jetson4`) and runs nothing. After the fresh install, do guidebook steps 1 and 2, give it a fixed address, and update this row.

## System version

Every Jetson must show the same line for `head -1 /etc/nv_tegra_release` (guidebook step 0, point 6).

| Name | Version line | Checked |
| --- | --- | --- |
| jetson2 | not checked yet | – |
| jetson3 | `# R36 (release), REVISION: 4.7, GCID: 42132812, BOARD: generic, EABI: aarch64, DATE: Thu Sep 18 22:54:44 UTC 2025` | 2026-12-07 |
| jetson4 | after the fresh install | – |
