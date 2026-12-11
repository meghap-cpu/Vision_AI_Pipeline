#!/usr/bin/env bash
# Sets up a jetson to run the vision node, the same way as the pilot (pilot-01).
# Safe to run again: every step checks first and skips what is already done.
#
# Usage (from the project folder, as the user who will run the node):
#   tools/install_node.sh --check [--container]          report only, change nothing
#   tools/install_node.sh [--container] [--node-id ID --hub URL] [--onnx DIR] [--start]
#     --container    run the node as a container (the pilot since 26 Nov; needs ~6 GB more disk for the image).
#                    Without it: the bare node (systemd service vision-node), for jetsons short of disk until they get SSDs.
#     --node-id ID   this jetson's name, e.g. edge-02 (rewrites the bootstrap file)
#     --hub URL      hub address, e.g. http://192.168.0.50:8100
#     --onnx DIR     folder holding the ONNX models (see MODELS below; copied next to the engines)
#     --start        start the node at the end
# Engines are always built on the jetson itself, never copied: about 45 min the first time. A container node builds
# them with the image's TensorRT (it can differ from the host's: JetPack 6.2.1 has 10.3.0.30, the image 10.3.0.26),
# into /var/lib/vision/models/trt-<TRT>, so an image with another TensorRT gets its own folder.
#
# Where things live         bare node                         container node
#   models + engines        models/                           /var/lib/vision/models/trt-<TRT from deploy/docker/.env>
#   who this jetson is      config/bootstrap.yaml             /var/lib/vision/bootstrap.yaml
#   outbox, photos          data/                             /var/lib/vision/data
#   started at boot by      vision-node.service               Docker (restart: unless-stopped) + jetson-clocks.service
set -u
cd "$(dirname "$0")/.." || exit 1
PROJECT=$(pwd); ME=$(id -un)
CHECK=0; CONTAINER=0; NODE_ID=""; HUB=""; ONNX_DIR=""; START=0
while [ $# -gt 0 ]; do
  case "$1" in
    --check) CHECK=1 ;; --start) START=1 ;; --container) CONTAINER=1 ;;
    --node-id) NODE_ID="$2"; shift ;; --hub) HUB="$2"; shift ;; --onnx) ONNX_DIR="$2"; shift ;;
    *) echo "unknown option: $1"; exit 2 ;;
  esac; shift
done
if [ -n "$NODE_ID" ] && [ -z "$HUB" ] || [ -z "$NODE_ID" ] && [ -n "$HUB" ]; then echo "give --node-id and --hub together"; exit 2; fi
# PY, TRTEXEC, UNIT, ROOT can be overridden from the environment (used to test this script off a jetson)
PY=${PY:-/usr/bin/python3}
TRTEXEC=${TRTEXEC:-/usr/src/tensorrt/bin/trtexec}
ROOT=${ROOT:-/var/lib/vision}
PYDS_URL="https://github.com/NVIDIA-AI-IOT/deepstream_python_apps/releases/download/v1.2.0/pyds-1.2.0-cp310-cp310-linux_aarch64.whl"
APT_PKGS="python3-gi python3-gst-1.0 python3-numpy python3-yaml python3-pip gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-plugins-ugly gstreamer1.0-libav g++"
MAXN=0  # nvpmodel mode 0 = MAXN on AGX Orin: the pilot since 23 Nov (all 16 cams at target under full PPE load)
COMPOSE="docker compose -f deploy/docker/compose.node.yaml"
if [ $CONTAINER = 1 ]; then
  VERSION=$(sed -n 's/^VERSION=//p' deploy/docker/.env); TRT=$(sed -n 's/^TRT=//p' deploy/docker/.env)
  [ -n "$VERSION" ] && [ -n "$TRT" ] || { echo "deploy/docker/.env needs VERSION and TRT"; exit 2; }
  IMAGE="local/vision-pipeline:$VERSION"; MODELS="$ROOT/models/trt-$TRT"; BOOTSTRAP="$ROOT/bootstrap.yaml"
  export GIT_COMMIT; GIT_COMMIT=$(git describe --always --dirty --abbrev=7 2>/dev/null || echo unknown)
else
  MODELS=models; BOOTSTRAP=config/bootstrap.yaml
fi
FAILS=0
step() { echo; echo "=== $*"; }
ok()   { echo "  ok: $*"; }
todo() { echo "  to do: $*"; }
bad()  { echo "  FAILED: $*"; FAILS=$((FAILS + 1)); }
run()  { if [ $CHECK = 1 ]; then todo "$*"; else "$@"; fi; }
trtexec() {  # runs in the models folder: the host's trtexec (bare) or the image's (container)
  if [ $CONTAINER = 1 ]; then docker run --rm --runtime nvidia -v "$MODELS:/m" -w /m --entrypoint "$TRTEXEC" "$IMAGE" "$@"
  else (cd "$MODELS" && "$TRTEXEC" "$@"); fi
}

step "1. This jetson matches the pilot ($([ $CONTAINER = 1 ] && echo "container node, image $IMAGE" || echo "bare node"))"
[ "$(uname -m)" = aarch64 ] && ok "arm64" || { bad "not a jetson (arm64)"; exit 1; }
L4T=$(head -1 /etc/nv_tegra_release 2>/dev/null | sed -E 's/# R([0-9]+) \(release\), REVISION: ([0-9.]+).*/\1.\2/')
[ "${L4T%%.*}" = 36 ] && ok "L4T $L4T (pilot: 36.4.7)" || { bad "L4T $L4T, need JetPack 6 (R36)"; exit 1; }
[ "$L4T" = 36.4.7 ] || echo "  note: L4T differs from the pilot's 36.4.7; engines are built here, so this is usually fine"
# DeepStream on the host: the bare node runs on it; both modes compile the output parsers against its headers
grep -q "Version: 7.1" /opt/nvidia/deepstream/deepstream/version 2>/dev/null && ok "DeepStream 7.1" || { bad "DeepStream 7.1 not installed"; exit 1; }
if [ $CONTAINER = 0 ]; then
  $PY -c 'import sys; sys.exit(sys.version_info[:2] != (3, 10))' && ok "system python 3.10" || { bad "/usr/bin/python3 is not 3.10"; exit 1; }
  [ -x "$TRTEXEC" ] && ok "trtexec" || { bad "trtexec missing at $TRTEXEC"; exit 1; }
fi

step "2. System packages"
[ $CONTAINER = 1 ] && APT_PKGS="g++"  # everything else is in the image
MISSING=$(for p in $APT_PKGS; do dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q "install ok installed" || echo "$p"; done | xargs)
if [ -z "$MISSING" ]; then ok "all installed"; else run sudo apt-get install -y --no-install-recommends $MISSING || bad "apt install"; fi
if [ $CONTAINER = 1 ]; then
  docker compose version > /dev/null 2>&1 && ok "docker compose ($(docker compose version --short))" || bad "docker compose missing (JetPack: sudo apt install docker-compose-plugin)"
  id -nG | grep -qw docker && ok "$ME is in the docker group" || bad "$ME not in the docker group: sudo usermod -aG docker $ME, then log in again"
  [ "$(docker info --format '{{.DefaultRuntime}}' 2>/dev/null)" = nvidia ] && ok "docker default runtime: nvidia" \
    || bad "docker's default runtime is not nvidia: set \"default-runtime\": \"nvidia\" in /etc/docker/daemon.json"
  grep -q '"max-size"' /etc/docker/daemon.json 2>/dev/null && ok "docker log limits in daemon.json" \
    || echo "  note: no log-opts in /etc/docker/daemon.json (the node's compose limits its own logs; other containers are not)"
else
  $PY -c 'import cv2' 2>/dev/null && ok "OpenCV $($PY -c 'import cv2; print(cv2.__version__)') (JetPack's own)" \
    || run sudo apt-get install -y libopencv-python || bad "OpenCV"
fi

step "3. Python packages"
if [ $CONTAINER = 1 ]; then ok "in the image"
else
  $PY -c 'import pyds' 2>/dev/null && ok "pyds" || run $PY -m pip install --user --no-deps "$PYDS_URL" || bad "pyds"
  [ "$($PY -c 'import yaml; print(yaml.__version__)' 2>/dev/null)" = 6.0.3 ] && ok "PyYAML 6.0.3" \
    || run $PY -m pip install --user --no-deps "PyYAML==6.0.3" || bad "PyYAML"
  NP=$($PY -c 'import numpy; print(numpy.__version__)' 2>/dev/null)
  [ "$NP" = 1.21.5 ] && ok "numpy 1.21.5" || echo "  note: numpy $NP (pilot: 1.21.5 from apt; pyds needs 1.x)"
  if [ $CHECK = 0 ]; then $PY -c 'import pyds, numpy, cv2, yaml, gi' 2>/dev/null && ok "node imports work (pyds, numpy, cv2, yaml, gi)" || bad "an import fails: $PY -c 'import pyds, numpy, cv2, yaml, gi'"; fi
fi

step "4. Output parsers (compiled here; the image copies them in)"
for f in parsers/*.cpp; do
  so="parsers/lib$(basename "$f" .cpp).so"
  if [ -f "$so" ] && [ "$so" -nt "$f" ]; then ok "$so"; continue; fi
  if [ $CHECK = 1 ]; then todo "compile $so"; continue; fi
  g++ -std=c++17 -O2 -shared -fPIC -o "$so.new" "$f" -I/opt/nvidia/deepstream/deepstream/sources/includes -I/usr/local/cuda/include \
    && mv "$so.new" "$so" && ok "compiled $so" || bad "compile $so"
done

if [ $CONTAINER = 1 ]; then
  step "4b. Image $IMAGE (commit $GIT_COMMIT) and node folders in $ROOT"
  if docker image inspect "$IMAGE" > /dev/null 2>&1; then
    ok "$IMAGE ($(docker image inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$IMAGE"))"
  elif [ $CHECK = 1 ]; then todo "build $IMAGE (~15 min the first time)"
  else $COMPOSE build && ok "built $IMAGE" || bad "build $IMAGE"; fi
  if [ $CHECK = 0 ] && docker image inspect "$IMAGE" > /dev/null 2>&1; then  # pyds needs the GPU libraries: only at run time
    docker run --rm --entrypoint python3 "$IMAGE" -c 'import pyds' && ok "pyds imports in the image" || bad "pyds does not import in $IMAGE"
  fi
  for d in "$ROOT/data" "$MODELS"; do
    if [ -d "$d" ] && [ -w "$d" ]; then ok "$d"
    elif [ $CHECK = 1 ]; then todo "make $d (owner $ME)"
    else sudo install -d -o "$ME" -g "$ME" "$d" && ok "made $d" || bad "make $d"; fi
  done
fi

step "5. Models (ONNX in $MODELS)"
[ -d "$MODELS" ] || run mkdir -p "$MODELS"
for m in yolo26s.onnx ppe-dyn-rgb01.onnx pose-rgb01.onnx spill_yolo26n.onnx; do
  if [ -s "$MODELS/$m" ]; then ok "$MODELS/$m"
  elif [ -n "$ONNX_DIR" ] && [ -s "$ONNX_DIR/$m" ]; then
    if [ $CHECK = 1 ]; then todo "copy $m from $ONNX_DIR"; else cp "$ONNX_DIR/$m" "$MODELS/" && ok "copied $m" || bad "copy $m"; fi
  else bad "$MODELS/$m missing: pass --onnx DIR"; fi
done

step "6. TensorRT engines (built here, never copied; ~45 min the first time)"
# name | onnx | input | min | opt | max   (same flags as the pilot's build logs)
while IFS='|' read -r ENG ONNX INP MIN OPT MAX; do
  LOG="$MODELS/build_${ENG%%_b[0-9]*}.log"
  if [ -s "$MODELS/$ENG" ]; then ok "$MODELS/$ENG"; continue; fi
  if [ $CHECK = 1 ]; then todo "build $MODELS/$ENG from $ONNX"; continue; fi
  if [ ! -s "$MODELS/$ONNX" ]; then bad "can't build $ENG: $MODELS/$ONNX missing"; continue; fi
  echo "  building $ENG (log: $LOG) ..."
  # trtexec --onnx="$ONNX" --saveEngine="$ENG" --fp16 \
  #    --minShapes="$INP:$MIN" --optShapes="$INP:$OPT" --maxShapes="$INP:$MAX" > "$LOG" 2>&1 ###old command to build

  trtexec --onnx="$ONNX" --saveEngine="$ENG" --fp16 \
   --minShapes="$INP:$MIN" --optShapes="$INP:$OPT" --maxShapes="$INP:$MAX" \
   --memPoolSize=workspace:1024 --builderOptimizationLevel=1 --maxAuxStreams=0 --avgTiming=1 \
   > "$LOG" 2>&1
  grep -q "&&&& PASSED" "$LOG" && ok "built $ENG ($(grep -oE 'Engine built in [0-9.]+ sec' "$LOG"))" \
    || { rm -f "$MODELS/$ENG"; bad "build $ENG: see $LOG"; }
done << 'EOF'
yolo26s_b16_fp16.engine|yolo26s.onnx|images|1x3x640x640|8x3x640x640|16x3x640x640
ppe-rgb01_b16_fp16.engine|ppe-dyn-rgb01.onnx|image|1x3x560x560|8x3x560x560|16x3x560x560
pose-rgb01_b32_fp16.engine|pose-rgb01.onnx|image|1x3x256x192|16x3x256x192|32x3x256x192
spill_yolo26n_b16_fp16.engine|spill_yolo26n.onnx|images|1x3x640x640|4x3x640x640|16x3x640x640
EOF

step "7. Power mode MAXN (mode $MAXN; check the site's power supply and the enclosure's heat)"
MODE=$(nvpmodel -q 2>/dev/null | tail -1)
if [ "$MODE" = $MAXN ]; then ok "nvpmodel mode $MAXN (MAXN)"
elif [ $CHECK = 1 ]; then todo "set nvpmodel mode $MAXN (now: $MODE)"
else sudo nvpmodel -m $MAXN < /dev/null && echo "  set MAXN; if nvpmodel asked for a reboot, reboot after this script" || bad "nvpmodel"; fi

step "8. This jetson's name and hub ($BOOTSTRAP)"
if [ -n "$NODE_ID" ]; then
  if [ $CHECK = 1 ]; then todo "write $BOOTSTRAP: $NODE_ID, ${HUB%/}"
  else printf '%s\n' '# Bootstrap: who I am and where my settings come from' "node_id: $NODE_ID" \
         "config_url: ${HUB%/}/api/v1/nodes/$NODE_ID/config" | sudo tee "$BOOTSTRAP" > /dev/null \
         && ok "$BOOTSTRAP: $NODE_ID, ${HUB%/}" || bad "write $BOOTSTRAP"; fi
  echo "  note: the hub needs hub/configs/$NODE_ID.yaml for this jetson"
elif [ -f "$BOOTSTRAP" ]; then ok "keeping $BOOTSTRAP ($(grep node_id "$BOOTSTRAP"))"
else bad "$BOOTSTRAP missing: pass --node-id and --hub"; fi

step "9. Started at boot"
if [ $CONTAINER = 1 ]; then
  # both would use the same cams, data and models: only one may run
  if systemctl is-enabled -q vision-node 2>/dev/null || systemctl is-active -q vision-node 2>/dev/null; then
    if [ $CHECK = 1 ]; then todo "stop and disable the bare node service (vision-node)"
    else sudo systemctl disable --now vision-node -q && ok "bare node service stopped and disabled" || bad "disable vision-node"; fi
  else ok "bare node service off"; fi
  if systemctl is-enabled -q jetson-clocks 2>/dev/null; then ok "jetson-clocks service (clocks locked at boot)"
  elif [ $CHECK = 1 ]; then todo "install and enable jetson-clocks.service"
  else sudo cp deploy/systemd/jetson-clocks.service /etc/systemd/system/ && sudo systemctl daemon-reload \
    && sudo systemctl enable --now jetson-clocks -q && ok "jetson-clocks installed and enabled" || bad "jetson-clocks service"; fi
  echo "  note: the container starts at boot once it has been started (--start): restart: unless-stopped"
else
  UNIT=${UNIT:-/etc/systemd/system/vision-node.service}
  WANT=$(sed -e "s|^User=.*|User=$ME|" -e "s|^WorkingDirectory=.*|WorkingDirectory=$PROJECT|" deploy/systemd/vision-node.service)
  if [ -f "$UNIT" ] && [ "$(cat "$UNIT")" = "$WANT" ]; then ok "vision-node service (user $ME, $PROJECT)"
  elif [ $CHECK = 1 ]; then todo "install $UNIT (user $ME, $PROJECT)"
  else echo "$WANT" | sudo tee "$UNIT" > /dev/null && sudo systemctl daemon-reload && sudo systemctl enable vision-node -q && ok "installed and enabled"; fi
  [ -n "$(docker ps -q -f name=vision-node 2>/dev/null)" ] && bad "a vision-node container is running: stop it first ($COMPOSE down)"
fi

step "10. Tests$([ $CONTAINER = 1 ] && echo " (the image's test stage: same code and libraries as the image)")"
if [ $CHECK = 1 ]; then todo "run tests/"
elif [ $CONTAINER = 1 ]; then
  docker build --target test -f deploy/docker/Dockerfile.jetson . > /tmp/t_image.log 2>&1 \
    && ok "all node tests pass in the image" || bad "tests in the image (see /tmp/t_image.log)"
else
  for t in tests/test_*.py; do m=$(basename "$t" .py)
    $PY -m "tests.$m" > "/tmp/t_$m.log" 2>&1 && echo "  PASS $m" || bad "$m (see /tmp/t_$m.log)"
  done
fi

if [ $START = 1 ] && [ $CHECK = 0 ] && [ $FAILS = 0 ]; then
  step "11. Start"
  if [ $CONTAINER = 1 ]; then $COMPOSE up -d && ok "started: docker logs -f docker-vision-node-1" || bad "compose up"
  else sudo systemctl restart vision-node && ok "started: journalctl -u vision-node -f"; fi
fi
echo
if [ $CHECK = 1 ]; then echo "check only: nothing was changed ($FAILS problem(s))"
elif [ $FAILS = 0 ]; then echo "done: this jetson is set up like the pilot"
else echo "done with $FAILS problem(s): fix them and run again"; fi
exit $FAILS
