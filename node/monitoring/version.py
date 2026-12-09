"""Which code is running: named in every health report and at start-up, so the hub (and CampNeuron) can tell which
jetson runs what, e.g. halfway through a rollout.
- In the image: VP_VERSION and VP_COMMIT are baked in at build (deploy/docker/Dockerfile.jetson; the version from deploy/docker/.env,
  the commit from git on the build machine, since .git is never in the image).
- Bare node (run from the git checkout): version "bare", commit from git; "-dirty" means uncommitted changes."""
import os
import subprocess

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # node/monitoring/ -> project folder


def info(env=os.environ, repo=REPO):
    version, commit = env.get("VP_VERSION") or "bare", env.get("VP_COMMIT")
    if not commit:
        try:
            commit = subprocess.run(["git", "-C", repo, "describe", "--always", "--dirty", "--abbrev=7"],
                                    capture_output=True, text=True, timeout=5).stdout.strip()
        except Exception:  # no git on this machine: the version still says enough
            commit = None
    return version, commit or "unknown"


VERSION, COMMIT = info()
