#!/bin/bash
# Stress test: the PPE model on every camera of pilot-01 (the heaviest load we have), to measure capacity.
#   tools/bench/stress_ppe.sh [minutes=10] [interval=0]      interval 0 = every frame, 1 = every 2nd frame
# Phases: 2 min normal settings, then the PPE model on cam00..cam15 for <minutes>; every 30 s one line: power mode,
# fps (cam00 target 10, others 5), slow cameras, dropped, overruns, memory, GPU busy and hottest temperature.
# Ends with the alert delay and the camera_slow events. Saving the settings restarts the node (twice: on and off).
# The settings are always restored (also on Ctrl+C / kill). Run from anywhere; log with:
#   nohup tools/bench/stress_ppe.sh > /tmp/stress_ppe.log 2>&1 &
cd "$(dirname "$0")/../../hub" || exit 1
MIN=${1:-10}; INTERVAL=${2:-0}
CFG=configs/pilot-01.yaml
BAK=../data/pilot-01.before_stress.yaml   # data/ is not in git and survives reboots
START=$(date +%s)
cp "$CFG" "$BAK"
restore() { if ! cmp -s "$CFG" "$BAK"; then cp "$BAK" "$CFG"; echo "$(date +%T) settings restored (node restarts)"; fi; }
trap 'restore; exit 1' INT TERM

psql() { sg docker -c "docker compose exec -T postgres psql -U vision -d vision -t -A -F ' ' -c \"$1\""; }
uptime() { psql "SELECT report->>'uptime_s' FROM nodes WHERE node_id='pilot-01'"; }
health() {
  psql "SELECT report FROM nodes WHERE node_id='pilot-01'" | /usr/bin/python3 -c "
import sys, json; r = json.loads(sys.stdin.read())
fps = r.get('cameras_fps') or {}; rest = [v for k, v in fps.items() if k != 'cam00'] or [None]
print(f\"up {r['uptime_s']:>6}s  cam00 {fps.get('cam00')}  others {min(rest)}-{max(rest)}  slow {len(r.get('cameras_slow') or {})}  \"
      f\"dropped {r['dropped_frames']}  overruns {sum((r.get('pipeline_overruns') or {}).values())}  rss {r['node_rss_mb']} MB\")"
}
gpu() {  # 30 s of tegrastats: average GPU busy, hottest junction temperature
  tegrastats --interval 1000 | head -30 | awk '{for (i = 1; i <= NF; i++) {
    if ($i == "GR3D_FREQ") {split($(i + 1), g, "%"); s += g[1]; n++}
    if ($i ~ /^tj@/) {t = substr($i, 4) + 0; if (t > m) m = t}}}
    END {printf "gpu %.0f%%  hottest %.0fC", s / n, m}'
}
delay() {
  psql "SELECT count(*), round(percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch from received - ts))::numeric, 2), round(percentile_cont(0.95) WITHIN GROUP (ORDER BY extract(epoch from received - ts))::numeric, 2) FROM events WHERE received > now() - interval '$1 minutes' AND severity IN ('warning','critical') AND camera_id NOT IN ('node','hub')" |
  awk '{print "alerts " $1 ", delay p50 " $2 " s, p95 " $3 " s"}'
}
phase() {
  echo "=== $1 ($(date +%T))"
  for i in $(seq 1 $(($2 * 2))); do echo "  $(date +%T)  $(health)  $(gpu)"; done   # gpu() itself takes 30 s
  echo "  summary: $(delay "$2")"
}
wait_restart() {  # $1: uptime before the change; done when it went below it (restarted) and is past 60 s
  echo "$(date +%T) waiting for the node to restart"
  for i in $(seq 1 60); do sleep 15; up=$(uptime); [ -n "$up" ] && [ "$up" -lt "$1" ] && [ "$up" -gt 60 ] && return; done
  echo "  node did not restart in 15 min"; restore; exit 1
}

echo "=== power $(nvpmodel -q | head -1 | sed 's/NV Power Mode: //'), GPU max $(( $(cat /sys/devices/platform/bus@0/17000000.gpu/devfreq/17000000.gpu/max_freq) / 1000000 )) MHz; PPE model on all 16 for $MIN min, interval $INTERVAL"
phase "normal settings" 2
up0=$(uptime)
/usr/bin/python3 - "$CFG" "$INTERVAL" <<'EOF' || { restore; exit 1; }
import sys
p, interval = sys.argv[1], int(sys.argv[2]); s = open(p).read()
old = "  tensor: image\n  cameras:\n  - cam07\n  - cam08\n"
assert s.count(old) == 1, "ppe model block not found as expected"
cams = "".join(f"  - cam{n:02d}\n" for n in range(16))
open(p, "w").write(s.replace(old, f"  tensor: image\n  interval: {interval}\n  cameras:\n" + cams))
print(f"PPE model now on cam00..cam15, interval {interval}")
EOF
wait_restart "$up0"
phase "PPE model on all 16 cameras" "$MIN"
restore
trap - INT TERM
echo "=== slow-camera events"
psql "SELECT to_char(ts AT TIME ZONE 'Asia/Kolkata', 'HH24:MI:SS'), camera_id, class, extra FROM events WHERE class LIKE 'camera_slow%' AND received > to_timestamp($START) ORDER BY ts"
echo "=== done $(date +%T); the node restarts once more with the normal settings"
