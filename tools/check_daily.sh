#!/bin/bash
# Daily checks on the hub's data (last 24 h by default): open incidents per use case (PPE should stay near 0),
# alerts per use case (spill should stay ~0), slow cams, refused events/photos, the node's restarts and temperature.
# Usage: tools/check_daily.sh [hours=24]     Writes nothing; read-only queries.
cd "$(dirname "$0")/../hub" || exit 1
HOURS=${1:-24}
sg docker -c "docker compose exec -T -e HOURS=$HOURS api-dashboard python -" <<'EOF'
import os
import psycopg
from psycopg.rows import dict_row
from app import background as b

h = int(os.environ["HOURS"])
with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as c:
    q = lambda sql, *a: c.execute(sql, a).fetchall()
    print(f"=== last {h} h ({q('SELECT now()::timestamp(0) AS t')[0]['t']} UTC)")
    print("\n-- alerts (warning/critical) and incidents per use case: open = no end yet")
    rows = q("""SELECT use_case, count(*) AS incidents, sum(alerts) AS alerts,
                       count(*) FILTER (WHERE NOT closed) AS still_open
                FROM (SELECT incident_id, min(use_case) AS use_case, bool_or(class = ANY(%s)) AS closed,
                             count(*) FILTER (WHERE severity IN ('warning', 'critical')) AS alerts
                      FROM events WHERE ts > now() - make_interval(hours => %s) GROUP BY incident_id
                      HAVING bool_or(severity IN ('warning', 'critical'))) x
                GROUP BY use_case ORDER BY alerts DESC""", b.ENDS, h)
    for r in rows:
        print(f"  {r['use_case']:<18} alerts {r['alerts']:>6}  incidents {r['incidents']:>6}  still open {r['still_open']:>4}")
    print("\n-- expected: ppe still open near 0, spill alerts ~0 (no real spills in the test clip)")
    for uc in ("ppe", "spill"):
        r = next((r for r in rows if r["use_case"] == uc), None)
        print(f"  {uc:<6} alerts {r['alerts'] if r else 0}, still open {r['still_open'] if r else 0}")
    print("\n-- system events")
    for r in q("""SELECT class, count(*) AS n FROM events WHERE ts > now() - make_interval(hours => %s)
                  AND class IN ('camera_slow', 'camera_offline', 'node_down', 'plugin_reset', 'plugin_error',
                                'settings_rejected', 'settings_rolled_back', 'engine_missing', 'disk_low',
                                'storage_full', 'vlm_down', 'incident_closed') GROUP BY class ORDER BY n DESC""", h):
        print(f"  {r['class']:<22} {r['n']}")
    print("\n-- node now (from its latest health report)")
    for r in q("SELECT node_id, last_seen::timestamp(0) AS seen, down_since, report FROM nodes ORDER BY node_id"):
        rep = r["report"] or {}
        temps = rep.get("temperatures_c") or {}
        hot = max(temps.values()) if temps else None
        print(f"  {r['node_id']}: seen {r['seen']}, {'DOWN since ' + str(r['down_since']) if r['down_since'] else 'up'}, "
              f"uptime {round(float(rep.get('uptime_s', 0)) / 3600, 1)} h, slow {rep.get('cameras_slow')}, "
              f"version {rep.get('version')} ({rep.get('commit')}), offline {rep.get('cameras_offline')}, unsent {rep.get('unsent_alerts')}, "
              f"events_refused {rep.get('events_refused')}, photos_refused {rep.get('photos_refused')}, "
              f"hottest {hot} C, disk free {rep.get('disk_free_gb')} GB")
EOF
B=$(ls -t /var/lib/vision-hub/backups/vision-*.dump 2>/dev/null | head -1)
echo; echo "-- hub database backup (tools/hub_backup.sh, nightly 03:15)"
if [ -z "$B" ]; then echo "  NONE: no backup in /var/lib/vision-hub/backups"
else echo "  newest $(basename "$B"), $(( ($(date +%s) - $(stat -c %Y "$B")) / 3600 )) h old$([ -n "$(find "$B" -mmin +1560)" ] && echo "  << OVER 26 h: check backup.log")"; fi
