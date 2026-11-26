#!/usr/bin/env bash
# Hub database backup: alerts, incidents and node state (Postgres in hub-postgres-1). Run nightly from cron:
#   15 3 * * * /home/megha/vision-pipeline/tools/hub_backup.sh >> /var/lib/vision-hub/backups/backup.log 2>&1
# Usage:
#   tools/hub_backup.sh                      dump now (pg_dump custom format, ~50 MB), check it reads, drop old ones
#   tools/hub_backup.sh --restore-test [F]   restore F (default: newest) into a scratch database, compare, drop it
# Kept on this jetson (BACKUP_DIR): protects against a broken database, a bad migration or a deleted Docker volume,
# NOT against losing this jetson's disk. Copy them off the machine once there is somewhere to put them (SSD / .154).
# Real restore (hub stopped first, so nothing writes meanwhile):
#   cd hub && docker compose stop api-dashboard
#   docker exec hub-postgres-1 dropdb -U vision vision && docker exec hub-postgres-1 createdb -U vision vision
#   docker exec -i hub-postgres-1 pg_restore -U vision -d vision < /var/lib/vision-hub/backups/<file>.dump
#   docker compose start api-dashboard
set -u
DIR=${BACKUP_DIR:-/var/lib/vision-hub/backups}
KEEP_DAYS=${KEEP_DAYS:-14}   # ~50 MB each: 14 days is under 1 GB
PG=${PG_CONTAINER:-hub-postgres-1}
SCRATCH=vision_restore_check  # never the live database, never vision_test (the hub tests use it)
say() { echo "$(date '+%F %T') hub_backup: $*"; }
die() { say "FAILED: $*"; exit 1; }
[ -d "$DIR" ] && [ -w "$DIR" ] || die "$DIR missing or not writable: sudo install -d -o $(id -un) -g $(id -un) $DIR"
psql() { docker exec "$PG" psql -U vision -tAq "$@"; }
counts() {  # exact row counts (the statistics' estimates can be far off)
  for t in $(psql -d "$1" -c "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1"); do
    echo -n "$t=$(psql -d "$1" -c "SELECT count(*) FROM $t") "; done; }

if [ "${1:-}" = --restore-test ]; then
  F=${2:-$(ls -t "$DIR"/vision-*.dump 2>/dev/null | head -1)}
  [ -s "$F" ] || die "no backup to test in $DIR"
  psql -d postgres -c "DROP DATABASE IF EXISTS $SCRATCH" && psql -d postgres -c "CREATE DATABASE $SCRATCH" || die "make $SCRATCH"
  docker exec -i "$PG" pg_restore -U vision -d "$SCRATCH" --no-owner < "$F" || { psql -d postgres -c "DROP DATABASE $SCRATCH"; die "restore of $F"; }
  GOT=$(counts "$SCRATCH"); LIVE=$(counts vision)
  psql -d postgres -c "DROP DATABASE $SCRATCH"
  say "restored $(basename "$F"): $GOT"
  say "live now:  $LIVE"
  for t in $LIVE; do  # every live table must be there, and not empty if the live one isn't
    name=${t%%=*}; n=${t#*=}; r=$(echo " $GOT " | grep -oE " $name=[0-9]+" | cut -d= -f2)
    [ -n "$r" ] || die "table $name missing from the backup"
    [ "$n" -gt 0 ] && [ "$r" -eq 0 ] && die "table $name empty in the backup ($n rows live)"
  done
  say "restore test passed"
  exit 0
fi

FREE_MB=$(df -Pm "$DIR" | awk 'NR==2 {print $4}')
[ "$FREE_MB" -gt 2048 ] || die "only $FREE_MB MB free: not filling the disk with a backup"
F="$DIR/vision-$(date +%F_%H%M).dump"
docker exec "$PG" pg_dump -U vision -d vision -Fc > "$F.tmp" || { rm -f "$F.tmp"; die "pg_dump"; }
docker exec -i "$PG" pg_restore --list < "$F.tmp" > /dev/null || { rm -f "$F.tmp"; die "the dump does not read back"; }
mv "$F.tmp" "$F"
# drop old ones, but always keep the newest 3 (a long hub outage must not delete every backup)
ls -t "$DIR"/vision-*.dump | tail -n +4 | while read -r old; do
  [ -n "$(find "$old" -mtime +"$KEEP_DAYS")" ] && rm -f "$old" && say "removed $(basename "$old")"
done
say "ok $(basename "$F") $(du -h "$F" | cut -f1); $(ls "$DIR"/vision-*.dump | wc -l) kept, $(du -sh "$DIR" | cut -f1) in $DIR"
