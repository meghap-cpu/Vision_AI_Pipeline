# Node exit codes

When `python3 -m node.main` ends, its exit code tells the supervisor (Docker, systemd, `tools/run_node.sh`, later K3s) what happened, and the supervisor decides whether to restart it. The node never restarts itself; it ends and lets the supervisor do it.

| Code | Meaning | Set where | Last log line to look for |
|---|---|---|---|
| **0** | Clean stop: SIGINT or SIGTERM (`docker stop`, `systemctl stop`, Ctrl+C). Workers are stopped and the outbox is closed. | `node/main.py`, end of `main()` | (none: the node just stops) |
| **1** | Something broke; restart it: | | |
| | • pipeline error (not a single camera: a camera error only logs) | `on_message` in `node/main.py` | `pipeline error at …` then `exiting with code 1 …` |
| | • end of stream (every source ended) | `on_message` | `pipeline ended (end of stream)` |
| | • main loop frozen 60 s (watchdog; workers are killed first) | `frozen()` in `node/main.py`, `node/monitoring/heartbeat.py` | `watchdog: main loop silent for N s …` |
| | • no bootstrap file (mount missing, or an empty folder) | `load_node` in `node/config/remote_config.py` | `no bootstrap file at …` |
| | • no settings: hub unreachable, no local copy, none in the bootstrap | `load_node` | `RuntimeError: no settings: …` |
| | • any uncaught Python error | anywhere | a traceback |
| **3** | Planned restart, nothing is wrong: | `RESTART_CODE` in `node/config/remote_config.py` | |
| | • new valid settings at the hub | `settings_changed` in `node/main.py` | `settings changed at the hub: restarting to apply them` |
| | • memory guard: main process over `retention.max_memory_gb` | `node/main.py` | `memory guard: main process at N MB …` |
| **137** | Killed (SIGKILL = 128 + 9): Docker after the 60 s stop grace, or the kernel's OOM killer. Not set by the node. | | none; for OOM: `dmesg \| grep -i oom` |
| **139** | Segfault (128 + 11), usually in native code (DeepStream, TensorRT, a parser `.so`). Not set by the node. | | none; the frames before it, `dmesg` |

A start-up error such as a missing bootstrap or no settings also ends with 1. The node can't fix it by itself, so it will crash again on every restart until someone fixes the file or the hub. The restart backoff (below) keeps that from becoming a tight loop. The error message is the last log line.

## What each supervisor does

| Code | Docker (`restart: unless-stopped`) | systemd (`deploy/systemd/vision-node.service`) | `tools/run_node.sh` | K3s (planned) |
|---|---|---|---|---|
| 0 | restarts, **unless stopped by hand** (`docker stop` / `kill` / `compose stop`: then it stays stopped, also after a reboot) | stays stopped (`RestartPreventExitStatus=0`) | stops | restarts (`restartPolicy: Always`) |
| 1 | restarts; delay doubles from 0.1 s, at most 1 min, reset once it runs 10 s | restarts after 5 s | restarts after 5 s | restarts; repeated crashes give `CrashLoopBackOff` (10 s doubling to 5 min) |
| 3 | restarts (as for 1) | restarts after 5 s (`SuccessExitStatus=3`: not logged as a failure) | restarts at once | restarts, **but counted as a crash**: several settings changes in a row could show `CrashLoopBackOff`. To fix before K3s: apply settings without exiting |
| 137 / 139 | restarts | restarts after 5 s | restarts after 5 s | restarts (137 from OOM shows as `OOMKilled`) |

Docker's HEALTHCHECK never restarts anything: it only marks the container `unhealthy`. A frozen node is restarted by its own watchdog (exit 1). K3s will use the same check as its liveness probe, and that probe *does* restart.

## The health check command

`python3 -m node.monitoring.heartbeat` exits **0** if the main loop wrote its heartbeat (`/dev/shm/vp-heartbeat`) under 60 s ago, and **1** if the heartbeat is older or missing. Docker marks the container unhealthy after 3 failures 30 s apart, so about 150 s after the freeze (5 min start-up grace).

## Finding the last exit code

```bash
docker inspect -f '{{.State.ExitCode}} restarts={{.RestartCount}} {{.State.FinishedAt}}' docker-vision-node-1
docker logs --tail 30 docker-vision-node-1            # the reason is in the last lines
systemctl status vision-node                          # bare node: "status=1/FAILURE" etc.
```
