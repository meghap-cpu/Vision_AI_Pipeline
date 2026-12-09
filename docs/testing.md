# Testing

How the system is tested, what each test covers, and how to write a new one. The step-by-step test run for a
newcomer is in the [README](../README.md) (Parts A to C).

## The layers

From fastest to slowest. Each layer catches what the one before can't.

| Layer | What it proves | Needs | Run it with | Time |
| --- | --- | --- | --- | --- |
| **1. Node tests** | Each rule, and the code around it, reacts the right way to made-up situations | Any Linux computer | `tools/run_tests.sh` | ~1 min |
| **2. Hub tests** | Incidents close correctly, and a slow database never freezes the hub | The hub's Postgres running | `tools/run_tests.sh --hub` | ~1 min |
| **3. Hub smoke test** | Real alerts and photos travel from the node's outbox to the hub, and resending creates no duplicates | A running hub | `python tools/hub_smoke_test.py [HUB_URL]` | ~10 s |
| **4. Image test stage** | The same node tests pass with the image's own libraries | A Jetson with Docker | `docker build --target test -f deploy/docker/Dockerfile.jetson .` | a few min |
| **5. Jetson with test cameras** | The whole thing works end to end: video, GPU, models, VLM, hub | A Jetson, the stand-in VLM, the test cameras | README Part A3 | 2–3 hours to set up |
| **6. Break tests** | It survives a dead camera, hub, VLM or node, a reboot, and new settings | As layer 5 | README A4, B4, C5 | ~1 hour |

Layers 1, 2 and 4 are a **gate**: `tools/release.sh` and `tools/install_node.sh` refuse to build or start
anything while one fails.

## 1. Node tests: tests/

```bash
tools/run_tests.sh                                # on a Jetson
PY=.venv/bin/python tools/run_tests.sh            # on a PC (install the packages first: pip install -e .)
python3 -m tests.test_crowd                       # one file, with its full output
```

`run_tests.sh` runs each file on its own, prints one line per file, and keeps each file's full output in a log
folder named at the top. It exits with 1 if anything failed.

No camera, GPU, DeepStream or network is needed. The tests feed the code made-up `Frame`s and `Obj`s
(`node/plugins/base.py`), fake VLMs and pretend hubs, and check what comes out.

| File | Covers |
| --- | --- |
| `test_crowd.py` | Crowd: one alert per crowd, people joining and leaving, tracker ID swaps, a crowd splitting |
| `test_fire_smoke.py` | Fire and smoke, with a fake VLM answering from a script |
| `test_housekeeping.py` | Unattended objects |
| `test_man_down.py` | Man down, on made-up skeletons |
| `test_motion.py` | Motion: still, moving, still again |
| `test_ppe.py` | Helmet and vest, at 3 checks per second |
| `test_spill.py` | Spills, with the spill model answering every 5th frame |
| `test_worker_at_height.py` | Worker at height, with a fake VLM |
| `test_handover.py` | A person who comes back with a new tracker ID keeps their timers and open incident |
| `test_worker.py` | A plugin that keeps failing, or has bad settings, only affects its own camera |
| `test_schedule.py` | Time windows, and a plugin pausing and resuming |
| `test_rules.py` | CampNeuron's rules turned into per-camera settings |
| `test_settings.py` | Bad settings are refused; rollback to last known good; the settings watcher |
| `test_pipeline_config.py` | Video pipeline settings that need no DeepStream; missing engines |
| `test_router.py` | Which use cases get which frames; photo requests expiring |
| `test_delivery.py` | Outbox and uploader, with a pretend hub that goes down and refuses a photo |
| `test_retention.py` | Storage clean-up never deletes anything not yet delivered |
| `test_disk_low.py` | `disk_low` opens once and closes with `disk_ok` |
| `test_heartbeat.py` | A frozen main loop ends the process |
| `test_supervisor.py` | Errors never escape a timer or probe; worker restart back-off |
| `test_watchdog_health.py` | Camera offline and slow alerts; one failing value never breaks the health report |
| `test_vlm_client.py` | A stuck VLM, a busy client, odd replies, one shared client per use case |
| `test_vlm_failover.py` | Switching to the backup VLM and back |
| `test_vlm_watch.py` | `vlm_down` and `vlm_up` |
| `test_version.py` | Every health report names the running version and commit |
| `test_hub_compose.py` | Every setting the hub's code reads actually reaches its container (skipped in the image) |

## 2. Hub tests: hub/tests/

`tools/run_tests.sh --hub` runs them inside the hub's container against a **scratch database**, `vision_test`,
made automatically. They never touch the live database.

| File | Covers |
| --- | --- |
| `test_incidents.py` | Incidents whose end can no longer come are closed (node restart, schedule pause, plugin reset) |
| `test_not_blocking.py` | A slow or stuck database never freezes the hub |

## 3. Hub smoke test

`tools/hub_smoke_test.py` uses the node's real `Outbox` and `Uploader` to send 7 alerts with photos to a hub,
then prints 6 checks. All must say `True`:

1. every alert was delivered;
2. the hub is healthy;
3. a worker-at-height warning, its escalation to critical and its end became one incident;
4. the photo is served as a JPEG;
5. only fire and smoke and the camera health incident are still open;
6. sending everything again created no duplicates.

## 5 and 6. On a Jetson

The test set-up replaces the outside world with stand-ins:

| Stand-in | Replaces | Tool |
| --- | --- | --- |
| **Test cameras** | CCTV cameras: mediamtx serves `test_clip.mp4` in a loop as `rtsp://127.0.0.1:8554/cam0` to `cam15` | `tools/bench/start_test_cameras.sh` |
| **Stand-in VLM** | The VLM Jetsons: answers every question with the contents of `/tmp/standin_vlm.json`, on ports 8001 (main) and 8002 (backup) | `tools/bench/standin_vlm.py` |
| **Test hub** | The central Jetson: the hub on the same Jetson, with its own test Kafka | `hub/compose.yaml` |

To make the stand-in VLM "see" fire, write `{"fire": true, "smoke": false}` to `/tmp/standin_vlm.json`. To kill
a camera, stop its ffmpeg (`pkill -f '8554/cam3$'`). The README's break-test tables (A4, B4, C5) list what should
happen for each.

## Tuning a rule on real video: tools/lab/

Changing a threshold and waiting for it to happen again on camera is slow. Instead:

```bash
python3 tools/lab/record_poses.py video.mp4 rec.jsonl --fps 5 [--ppe]   # on a Jetson: what the AI sees, once
python3 tools/lab/replay.py rec.jsonl man_down '{"angle_fallen_min": 70}'  # anywhere: replay through one plugin
```

The replay runs in seconds, so you can try many settings on the same recording.

## Writing a test

Each test file is a plain Python script: no test framework.

- Name it `tests/test_<thing>.py`, and give it a `run()` and an `if __name__ == "__main__":` block.
  `run_tests.sh` fails a file without one, because it would otherwise run nothing and look like a pass.
- Tell a story with made-up frames. Use `ts` (seconds) for time, never real waiting: 60 seconds of video runs in
  a moment.
- Check with `assert`, and say what went wrong: `assert got == ["crowd_start", "crowd_end"], got`.
- End with one `PASS:` line saying what the test proved.

A minimal example, in the style of `tests/test_crowd.py`:

```python
"""Crowd: 5 people together for 3 s raise one alert. Run: python3 -m tests.test_example"""
from node.plugins.base import Frame, Obj
from node.plugins.crowd import CrowdPlugin


def run():
    plugin = CrowdPlugin("cam-test", {"min_people": 4})
    people = [Obj(track_id=n, class_id=0, confidence=0.9, box=(0.40 + 0.02 * n, 0.45, 0.43 + 0.02 * n, 0.6))
              for n in range(5)]
    got = [ev["class"] for n in range(15) for ev in plugin.on_frame(Frame("cam-test", n, n / 5, people))]
    assert got == ["crowd_start"], got
    print("PASS: one alert for one crowd")


if __name__ == "__main__":
    run()
```

A new test file is picked up by `run_tests.sh` and the image's test stage automatically.
