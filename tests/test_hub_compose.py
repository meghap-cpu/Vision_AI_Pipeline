"""Every setting the hub code reads reaches its container: a variable missing from hub/compose.yaml is silently
ignored even when set in hub/.env. Run: python3 -m tests.test_hub_compose"""
import pathlib, re

import yaml

HUB = pathlib.Path(__file__).resolve().parent.parent / "hub"


def run():
    code = "".join(p.read_text() for p in (HUB / "app").glob("*.py"))
    read = set(re.findall(r'os\.environ(?:\.get\(|\[)"([A-Z_]+)"', code))
    passed = set(yaml.safe_load((HUB / "compose.yaml").read_text())["services"]["api-dashboard"]["environment"])
    missing = sorted(read - passed)
    assert read and not missing, f"hub code reads these but compose.yaml never passes them: {missing}"
    print(f"ok  all {len(read)} settings the hub reads are passed to its container")
    print("PASS: hub settings in .env reach the code")


if __name__ == "__main__":
    run()
