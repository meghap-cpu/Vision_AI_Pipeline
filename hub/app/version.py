"""Which hub code is running: named in /health and at start-up, so you can tell which hub a machine runs and go back
to an old one by its number.
- In the image: HUB_VERSION and HUB_COMMIT are baked in at build (hub/Dockerfile; the version from hub/compose.yaml,
  the commit from tools/release_hub.sh). They are not settings: hub/.env never sets them.
- Run outside the image (tests, a checkout): "dev"."""
import os

VERSION = os.environ.get("HUB_VERSION") or "dev"
COMMIT = os.environ.get("HUB_COMMIT") or "unknown"
