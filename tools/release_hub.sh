#!/usr/bin/env bash
# Builds a hub release: the image local/vision-hub:<VERSION> (VERSION: HUB_VERSION's default in hub/compose.yaml), from
# committed code only, after every test passed, and tags the commit hub-v<VERSION> so the version always means the
# same code. Old images stay on the machine, so going back is starting an old version again (below).
# Refuses: uncommitted changes, a version already released from other code, a failing test.
# Usage: raise the version in hub/compose.yaml (both lines), commit, then on the boss (hub's postgres running):
#   tools/release_hub.sh            build + test + tag (the running hub is not touched)
#   tools/release_hub.sh --deploy   ... then replace the running hub with it
# A version already released (tag hub-v<VERSION> on this commit) but not on this machine is built again from the
# same code: a new boss, or going back to a version whose image is gone (git checkout hub-v<old> first).
# Go back to an older hub (the database keeps its alerts):
#   cd hub && HUB_VERSION=<old> docker compose up -d api-dashboard
# To stay on it, put HUB_VERSION=<old> in hub/.env; take that line out again to go forward.
set -u
cd "$(dirname "$0")/.." || exit 1
DEPLOY=0; [ "${1:-}" = --deploy ] && DEPLOY=1
die() { echo "release_hub: $*" >&2; exit 1; }

VERSION=$(sed -n 's/^ *image: local\/vision-hub:\${HUB_VERSION:-\([^}]*\)}.*/\1/p' hub/compose.yaml)
[ -n "$VERSION" ] || die "no version in hub/compose.yaml (image: local/vision-hub:\${HUB_VERSION:-<version>})"
[ -z "${HUB_VERSION:-}" ] || die "HUB_VERSION=$HUB_VERSION is set in this shell: unset it (a release builds hub/compose.yaml's)"
grep -q "^HUB_VERSION=" hub/.env 2>/dev/null && die "hub/.env pins HUB_VERSION (staying on an old hub): take that line out first"
IMAGE=local/vision-hub:$VERSION

# 1. only committed code: what is built is exactly the commit named in the image
[ -z "$(git status --porcelain --untracked-files=no)" ] || die "uncommitted changes (git status): commit them first"
[ -z "$(git status --porcelain -- hub/app hub/requirements.txt hub/Dockerfile)" ] \
  || die "untracked files in hub/app would go into the image: commit or remove them"
COMMIT=$(git rev-parse --short=7 HEAD)

# 2. a version is used once: the same number must never mean two different builds
REBUILD=0
if TAGGED=$(git rev-list -n1 "hub-v$VERSION" 2>/dev/null); then
  [ "$TAGGED" = "$(git rev-parse HEAD)" ] \
    || die "hub-v$VERSION is commit ${TAGGED:0:7}, this is $COMMIT: raise the version in hub/compose.yaml (or git checkout hub-v$VERSION to rebuild it)"
  REBUILD=1
fi
docker image inspect "$IMAGE" > /dev/null 2>&1 && die "$IMAGE already exists on this machine. Start it: cd hub && docker compose up -d api-dashboard.
  Built by hand, not by this tool? Remove it (docker image rm $IMAGE) and run again."

# 3. tests: node tests and the hub's own, in their own image (local/vision-hub:test)
echo "=== hub release $VERSION ($COMMIT)$([ $REBUILD = 1 ] && echo ": rebuilding the released code")"
tools/run_tests.sh --hub || die "tests failed (the hub tests need its postgres: cd hub && docker compose up -d postgres)"

# 4. build, check, tag
echo "=== build $IMAGE"
(cd hub && GIT_COMMIT=$COMMIT docker compose build -q api-dashboard) || die "build failed"
GOT=$(docker run --rm --entrypoint python "$IMAGE" -c 'from app.version import VERSION, COMMIT; print(VERSION, COMMIT)')
[ "$GOT" = "$VERSION $COMMIT" ] || { docker image rm "$IMAGE" > /dev/null; die "$IMAGE says '$GOT', not '$VERSION $COMMIT'"; }
echo "  ok: $IMAGE says version $VERSION, commit $COMMIT"
if [ $REBUILD = 0 ]; then
  git tag -a "hub-v$VERSION" -m "hub image $VERSION" && echo "  ok: tagged hub-v$VERSION (push it: git push origin hub-v$VERSION)"
fi

if [ $DEPLOY = 1 ]; then
  echo "=== deploy"
  (cd hub && docker compose up -d api-dashboard) || die "compose up failed"
fi
echo "released $IMAGE ($COMMIT)$([ $DEPLOY = 1 ] && echo ", running" || echo "; to run it: cd hub && docker compose up -d api-dashboard")"
echo "older versions, to go back to: $(docker image ls --format '{{.Tag}}' local/vision-hub | grep -vx "test\|$VERSION" | tr '\n' ' ')"
