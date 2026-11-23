# Kafka contract: changes since 16 Nov

Topic `safety.alerts`. Message fields are unchanged; there are three new `event` values and one change in when the
`snapshot` link is filled. Times below are site time (+04:00).

## New events

| `event` | `rule` | `severity` | Means | Ends the incident? |
|---|---|---|---|---|
| `camera_slow` | Camera health | warning | A camera has analysed fewer than 90% of its frames per second for 2 min (median), e.g. the jetson is overloaded | No: starts one |
| `camera_slow_end` | Camera health | info | The camera has been back to speed for 1 min | Yes |
| `incident_closed` | the closed incident's own rule | info | The incident's normal end can no longer come, so the hub closes it (see below) | Yes |

Both `camera_slow` and `camera_slow_end` carry the same `incident_id`, as with `camera_offline` / `camera_online`.

### Changed: these incidents now close

| Rule | Was ("Closed by" in the contract) | Now |
|---|---|---|
| PPE (helmet, vest) | Nothing, one alert then a cooldown | `no_hardhat_end` / `no_vest_end` (info) when the person wears it again, leaves the zone, or is gone for 10 sec. This answers the contract's open question on PPE ends |
| Man-down | `man_down_end` when the person gets up | Also sent if the person is not seen for 60 sec |
| Any incident | Some never closed | `incident_closed` (below) |

### Sent today but missing from the contract

All three are warnings, so they reach Kafka. **None of them has an end event yet**: treat them as notices, not open incidents.

| `event` | `rule` | Means |
|---|---|---|
| `settings_rejected` | Edge node health | The jetson refused new settings from the hub; it keeps running on the old ones |
| `settings_rolled_back` | Edge node health | New settings failed to start 3 times; the jetson went back to the last good ones |
| `engine_missing` | Edge node health | A model file is missing on the jetson; that model does not run |

### When `incident_closed` is sent

It carries the `incident_id`, `rule`, `instance` and `camera` of the incident it closes.

| Why | When |
|---|---|
| Node restart | The jetson restarted. What it had open before cannot end any more. |
| Schedule pause | A use case paused for its schedule, e.g. at 18:00. |
| Plugin reset | A use case restarted after errors. |
| Reviewed | An operator closed it on the hub dashboard, e.g. a worker-at-height High after checking footage. |

The reason is not in the message yet (see open question 1).

**Your side:** treat `incident_closed` like any other end event. Close the incident with that `incident_id`.

### Examples (real messages from the pilot)

```json
{"rule": "Camera health", "instance": "cam00", "camera": "cam00", "track_id": null, "severity": "warning",
 "event": "camera_slow", "model": null, "snapshot": null, "clip": null, "time": "2026-11-20T10:49:00+04:00",
 "incident_id": "pilot-01:cam00:health:slow:1795157210", "event_id": "18bcc6b8-1021-4f89-aefe-a02a05f7681e",
 "node": "pilot-01", "site": "camp-01"}
```

```json
{"rule": "Harness at Height", "instance": "Scaffold A", "camera": "cam13", "track_id": null, "severity": "info",
 "event": "incident_closed", "model": null, "snapshot": null, "clip": null, "time": "2026-11-19T14:37:33+04:00",
 "incident_id": "pilot-01:cam13:worker_at_height:1671@1795084635.1", "event_id": "49bc3af8-9b76-4ac5-b0c8-dc7ccc07a092",
 "node": "pilot-01", "site": "camp-01"}
```

## Change: alerts wait for their photo

Before, about 2.6% of alerts reached Kafka with `"snapshot": null` although a photo arrived a moment later. Now the
hub holds an alert whose photo is on its way for up to 3 sec. Photos come about 15 ms after the alert, at worst 0.8 sec,
so alerts are not noticeably later.

Later events of the same incident wait behind it, so an end never arrives before its start. If the photo never comes,
the alert is sent without one after 3 sec.

**Your side:** a `snapshot` of `null` now means there is no photo (normal for health events and ends), not "not yet".

## Correction: `vision.health` time

The contract says `time` is in site time. Until 23 Nov it was the jetson's own clock (`+05:30` on the pilot, not the
site's `+04:00`): the right moment, with a different offset. **Fixed on 23 Nov:** `time` is now in site time, like the
alerts (e.g. `2026-11-23T14:00:00+04:00`). Messages from before then carry the jetson's offset (`+05:30`, or `+00:00` since the node runs
in a container), so keep parsing the offset; never assume it.

## Open questions for you

1. **Details on system events.** The hub stores details it does not send yet:
    - `camera_slow`: `fps`, `target_fps`;
    - `incident_closed`: `why` (`node_restart`, `schedule_paused`, `plugin_reset`, `reviewed`), plus `by` and `note` when reviewed.

   Should we add a `details` object to the message? This is the same question as the contract's "details object on
   system events".
2. **Showing `incident_closed`.** Should it look different from a normal end, e.g. "closed by the system" vs "ended"?
