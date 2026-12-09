"""Which code is running: every health report names the image version and git commit, so the hub (and later
CampNeuron) can tell which jetson runs what after a rollout. Run: python3 -m tests.test_version"""
import os, subprocess, tempfile

from node.monitoring import version
from node.monitoring.health import HealthReporter

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_image_values_win():
    assert version.info({"VP_VERSION": "0.9.3", "VP_COMMIT": "abc1234"}) == ("0.9.3", "abc1234")
    print("ok  in the image: version and commit baked in at build")


def test_bare_node_reads_git():
    if not os.path.isdir(os.path.join(REPO, ".git")):  # inside the image: no git checkout to compare with
        print("skip  bare node test: not a git checkout")
        return
    want = subprocess.run(["git", "-C", REPO, "describe", "--always", "--dirty", "--abbrev=7"],
                          capture_output=True, text=True).stdout.strip()
    assert version.info({}, REPO) == ("bare", want), version.info({}, REPO)
    print(f"ok  bare node (git checkout): version 'bare', commit {want}")


def test_no_git_is_unknown():
    assert version.info({}, tempfile.mkdtemp()) == ("bare", "unknown")
    assert version.info({"VP_VERSION": "0.9.3", "VP_COMMIT": ""}, tempfile.mkdtemp()) == ("0.9.3", "unknown")
    print("ok  no git and nothing baked in: commit 'unknown', never a crash")


def test_health_report_names_the_code():
    r = HealthReporter.__new__(HealthReporter)  # no thread, no hub: just the report
    r.node_id, r.site_id, r.started, r.data_dir, r.gpu_load, r.temps, r.status = "pilot-01", "camp", 0, "/", None, {}, {}
    h = r.report()
    assert (h["version"], h["commit"]) == (version.VERSION, version.COMMIT), h
    print(f"ok  health report: version {h['version']}, commit {h['commit']}")


def run():
    test_image_values_win(); test_bare_node_reads_git(); test_no_git_is_unknown(); test_health_report_names_the_code()
    print("PASS: every health report says which code runs")


if __name__ == "__main__":
    run()
