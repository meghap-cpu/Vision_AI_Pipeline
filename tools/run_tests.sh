#!/bin/bash
# Runs every test: the node tests (tests/test_*.py, each one runs itself) and, with --hub, the hub tests in the hub
# container against the scratch database vision_test (never the live one). One line per file; full output of each
# in the log folder. Exit code 1 if anything failed, so it can gate a deploy. The hub tests build and use their own
# image local/vision-hub:test, never a release's (tools/release_hub.sh).
#   tools/run_tests.sh          node tests (~1 min, no GPU, no cameras needed)
#   tools/run_tests.sh --hub    node tests + hub tests (needs the hub's postgres running)
cd "$(dirname "$0")/.." || exit 1
LOG=/tmp/tests_$(date +%Y%m%d_%H%M%S); mkdir -p "$LOG"
export PYTHONDONTWRITEBYTECODE=1
failed=(); n=0; start=$(date +%s)

check() {  # $1 name, then the command; a file that has no __main__ would run nothing and "pass", so that fails too
  local name=$1; shift; n=$((n + 1)); local t0=$(date +%s)
  if timeout 300 "$@" > "$LOG/$name.log" 2>&1; then
    printf "  ok    %-28s %3ss\n" "$name" $(( $(date +%s) - t0 ))
  else
    printf "  FAIL  %-28s %3ss  %s\n" "$name" $(( $(date +%s) - t0 )) "$(grep -v "^\s*$" "$LOG/$name.log" | tail -1 | cut -c1-90)"
    failed+=("$name")
  fi
}

echo "=== node tests (logs in $LOG)"
for f in tests/test_*.py; do
  name=$(basename "$f" .py)
  if ! grep -q '__name__ == "__main__"' "$f"; then echo "  FAIL  $name: no __main__, would run nothing"; failed+=("$name"); continue; fi
  check "$name" /usr/bin/python3 -m "tests.$name"
done

if [ "$1" = "--hub" ]; then
  echo "=== hub tests (scratch database vision_test)"
  # the scratch database is made here if missing (a new hub has only the live one); never touches the live database
  if sg docker -c "cd hub && docker compose exec -T postgres psql -U vision -d postgres -tAc \
      \"SELECT 1 FROM pg_database WHERE datname = 'vision_test'\"" 2>"$LOG/vision_test.log" | grep -qx 1; then :
  elif sg docker -c "cd hub && docker compose exec -T postgres createdb -U vision vision_test" >>"$LOG/vision_test.log" 2>&1; then
    echo "  made the scratch database vision_test"
  else
    echo "  FAIL  vision_test: cannot reach the hub's postgres or make the database (start it: cd hub && docker compose up -d postgres)"
    failed+=("vision_test"); n=$((n + 1))
  fi
  for f in hub/tests/test_*.py; do
    name=$(basename "$f" .py)
    check "hub.$name" sg docker -c "cd hub && HUB_VERSION=test docker compose run --build --rm --no-deps -v ./app:/app/app -v ./tests:/app/tests \
      api-dashboard sh -c 'DATABASE_URL=\${DATABASE_URL%/*}/vision_test python -m tests.$name'"
  done
fi

echo "=== $((n - ${#failed[@]}))/$n passed in $(( $(date +%s) - start )) s${failed:+; FAILED: ${failed[*]}}"
[ ${#failed[@]} -eq 0 ]
