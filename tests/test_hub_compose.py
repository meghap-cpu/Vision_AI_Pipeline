"""Every setting the hub code reads reaches its container: a variable missing from hub/compose.yaml is silently
ignored even when set in hub/.env. The hub's version is baked into its image instead, from one number in compose.yaml.
Run: python3 -m tests.test_hub_compose"""
import pathlib, re

import yaml

HUB = pathlib.Path(__file__).resolve().parent.parent / "hub"
BAKED = {"HUB_VERSION", "HUB_COMMIT"}  # set in the image at build (hub/Dockerfile), never settings in hub/.env


def run():
    code = "".join(p.read_text() for p in (HUB / "app").glob("*.py"))
    read = set(re.findall(r'os\.environ(?:\.get\(|\[)"([A-Z_]+)"', code))
    passed = set(yaml.safe_load((HUB / "compose.yaml").read_text())["services"]["api-dashboard"]["environment"])
    missing = sorted(read - passed - BAKED)
    assert read and not missing, f"hub code reads these but compose.yaml never passes them: {missing}"
    print(f"ok  all {len(read - BAKED)} settings the hub reads are passed to its container")

    docker = (HUB / "Dockerfile").read_text()
    assert all(re.search(rf"^ENV .*\b{v}=", docker, re.M) for v in BAKED), f"hub/Dockerfile must set {sorted(BAKED)}"
    assert not BAKED & passed, "compose.yaml must not pass the version as a setting: it would override the image's own"
    svc = yaml.safe_load((HUB / "compose.yaml").read_text())["services"]["api-dashboard"]
    image = re.fullmatch(r"local/vision-hub:\$\{HUB_VERSION:-([0-9]+\.[0-9]+\.[0-9]+)\}", svc["image"])
    assert image, f"api-dashboard image must be local/vision-hub:${{HUB_VERSION:-<x.y.z>}}, not {svc['image']}"
    arg = svc["build"]["args"]["VERSION"]
    assert arg == f"${{HUB_VERSION:-{image[1]}}}", f"build arg VERSION ({arg}) must match the image's version {image[1]}"
    print(f"ok  hub version {image[1]}: one number names the image and is baked into it")
    print("PASS: hub settings in .env reach the code; the hub's version is in one place")


if __name__ == "__main__":
    run()
