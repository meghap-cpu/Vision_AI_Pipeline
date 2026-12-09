#!/usr/bin/env bash
# Builds a node release: the image local/vision-pipeline:<VERSION> (VERSION from deploy/docker/.env), from committed code only,
# after every test passed, and tags the commit node-v<VERSION> so the version always means the same code.
# Refuses: uncommitted changes, a version already released (git tag or image), a failing test.
# Usage: raise VERSION in deploy/docker/.env, commit, then
#   tools/release.sh            build + test + tag (the running node is not touched)
#   tools/release.sh --deploy   ... then replace the running node with it
# Later (K3s): with REGISTRY set in deploy/docker/.env the image is also pushed, so every jetson pulls the same build.
set -u
cd "$(dirname "$0")/.." || exit 1
DEPLOY=0; [ "${1:-}" = --deploy ] && DEPLOY=1
die() { echo "release: $*" >&2; exit 1; }

VERSION=$(sed -n 's/^VERSION=//p' deploy/docker/.env); REGISTRY=$(sed -n 's/^REGISTRY=//p' deploy/docker/.env)
[ -n "$VERSION" ] || die "no VERSION in deploy/docker/.env"
IMAGE="${REGISTRY:-local}/vision-pipeline:$VERSION"

# 1. only committed code: what is built is exactly the commit named in the image
[ -z "$(git status --porcelain --untracked-files=no)" ] || die "uncommitted changes (git status): commit them first"
[ -z "$(git status --porcelain -- node config tests deploy/docker parsers)" ] \
  || die "untracked files in node/ config/ tests/ deploy/docker/ parsers/ would go into the image: commit or remove them"
COMMIT=$(git rev-parse --short=7 HEAD)

# 2. a version is used once: the same number must never mean two different builds
git rev-parse -q --verify "refs/tags/node-v$VERSION" > /dev/null && die "node-v$VERSION already released ($(git rev-list -n1 --abbrev-commit "node-v$VERSION")): raise VERSION in deploy/docker/.env"
docker image inspect "$IMAGE" > /dev/null 2>&1 && die "$IMAGE already exists: raise VERSION in deploy/docker/.env"

# 3. tests: on the host (incl. the hub's compose check), then inside the image's own libraries (test stage)
echo "=== release $VERSION ($COMMIT)"
tools/run_tests.sh || die "tests failed on the host"
echo "=== tests in the image (test stage)"
docker build -q --target test -f deploy/docker/Dockerfile.jetson . > /dev/null || die "tests failed in the image: docker build --target test -f deploy/docker/Dockerfile.jetson ."
echo "  ok: all node tests pass in the image"

# 4. build, check, tag
echo "=== build $IMAGE"
GIT_COMMIT=$COMMIT docker compose -f deploy/docker/compose.node.yaml build -q || die "build failed"
docker run --rm --entrypoint python3 "$IMAGE" -c 'import pyds' || die "pyds does not import in $IMAGE"
[ "$(docker image inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$IMAGE")" = "$COMMIT" ] \
  || die "$IMAGE does not carry commit $COMMIT"
git tag -a "node-v$VERSION" -m "node image $VERSION" && echo "  ok: tagged node-v$VERSION (push it: git push origin node-v$VERSION)"
if [ -n "$REGISTRY" ]; then docker push "$IMAGE" || die "push to $REGISTRY failed"; fi

if [ $DEPLOY = 1 ]; then
  echo "=== deploy"
  GIT_COMMIT=$COMMIT docker compose -f deploy/docker/compose.node.yaml up -d || die "compose up failed"
fi
echo "released $IMAGE ($COMMIT)$([ $DEPLOY = 1 ] && echo ", running" || echo "; to run it: docker compose -f deploy/docker/compose.node.yaml up -d")"
echo "keep the previous image for rollback; older ones: docker image rm ${REGISTRY:-local}/vision-pipeline:<old>"
