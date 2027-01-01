"""Run the tests of one microservice exactly as CI does (also runnable locally): inside Docker, from tracked files only.

  python tools/ci/service_tests.py ms05            # one service
  python tools/ci/service_tests.py library         # the shared JWT / observability library
  python tools/ci/service_tests.py --list

* Services with a `test` build target (ms03, ms05, ms07) run that image's own command (Ruff + pytest).
* The others (ms01, ms04 registry, ms06) are built from their runtime Dockerfile; their `tests/` folder is mounted
  read-only and pytest is installed into a throw-away folder of the container (never into the image; this step needs the network).
* ms02 (computer vision) needs the heavy PyTorch/Anomalib base image `vq360-ms02-base:cpu` (build it first:
  `python docker/net4/net4.py build vq360-ms02-base`): it is run by the separate `ci-heavy` workflow, not on every pull request.
No volume, model, secret or network of a running stack is used; images are tagged `vq360-ci-*` and not pushed.
"""

# ruff: noqa: E501
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
JWT = ["--build-context", f"jwt-contract={(REPO / 'packages' / 'vq360-jwt-contract').as_posix()}"]
SERVICES: dict[str, dict[str, Any]] = {
    "ms01": {"context": "services/ms01-inspection", "mode": "runtime", "pip": ["pytest", "httpx", "pillow"]},
    "ms02": {
        "context": "services/ms02-computer-vision", "mode": "repo", "heavy": True,
        "args": ["--build-arg", "CPU_IMAGE=vq360-ms02-base:cpu"], "pip": ["pytest", "httpx", "pillow"],
    },  # MS02 tests locate the repository root (parents[3]): they run against the mounted repository
    "ms03": {"context": "services/ms03-data-engineering", "mode": "target", "mounts": ["tools"]},
    "ms04": {
        "context": "services/ms04-ml-lifecycle", "mode": "runtime", "file": "Dockerfile.registry",
        "pip": ["pytest", "httpx"], "tests": ["test_governance.py", "test_catalogue_migration.py", "test_observability.py"],
    },
    # tracking image = locked venv only: the whole repository (benchmark worker helpers) is mounted read-only
    "ms04-tracking": {
        "context": "services/ms04-ml-lifecycle", "mode": "repo", "pip": ["pytest"],
        "tests": ["test_tracking.py", "test_evaluation.py"], "path": ["/r/services/ms02-computer-vision/benchmark"],
    },
    "ms05": {"context": "services/ms05-quality-intelligence", "mode": "target"},
    "ms06": {"context": "services/ms06-assistant", "mode": "runtime", "pip": ["pytest", "httpx"], "service_mount": True},
    "ms07": {"context": "services/ms07-authentication", "mode": "target"},
}
TEST_BASE = "python:3.13-slim-bookworm"  # same base as the MS06 runtime; only used to fetch the test packages
PIP = "P=pip; [ -x /usr/local/bin/pip ] && P=/usr/local/bin/pip; $P"  # POSIX sh (dash): no command substitution tricks


def run(command: list[str]) -> int:
    print("+", " ".join(command), flush=True)
    return subprocess.run(command, cwd=REPO).returncode


def library() -> int:
    """The shared library has no Dockerfile of its own: run its tests in a service image that carries the dependencies."""
    image = "vq360-ci-library"
    code = run(["docker", "build", "-q", "--target", "runtime", *JWT, "-t", image, "services/ms05-quality-intelligence"])
    if code:
        return code
    root = (REPO / "packages" / "vq360-jwt-contract").as_posix()
    script = f"{PIP} install -q --target /tmp/pt pytest httpx pyjwt cryptography && PYTHONPATH=/o:/tmp/pt python -m pytest -q -p no:cacheprovider /t"
    return run([
        "docker", "run", "--rm", "--entrypoint", "sh", "-v", f"{root}/src:/o:ro", "-v", f"{root}/tests:/t:ro",
        image, "-c", script,
    ])


def service(name: str) -> int:
    spec = SERVICES[name]
    image = f"vq360-ci-{name}"
    build = ["docker", "build", "-q", *JWT, *spec.get("args", []), "-t", image]
    if spec["mode"] == "target":
        build[2:2] = ["--target", "test"]
    if spec.get("file"):
        build += ["-f", f"{spec['context']}/{spec['file']}"]
    code = run([*build, spec["context"]])
    if code:
        return code
    if spec["mode"] == "target":
        # tools/ is not part of the runtime image (allow-list .dockerignore): mount it read-only for the tests that import it.
        mounts = [x for m in spec.get("mounts", []) for x in ("-v", f"{(REPO / spec['context'] / m).as_posix()}:/app/{m}:ro")]
        return run(["docker", "run", "--rm", "--network", "none", *mounts, image])
    packages = " ".join(spec["pip"])
    selected = " ".join(f"tests/{name}" for name in spec.get("tests", [])) or "tests"
    extra = "".join(f":{item}" for item in spec.get("path", []))
    if spec["mode"] == "repo":
        mounts, workdir, python = ["-v", f"{REPO.as_posix()}:/r:ro"], f"/r/{spec['context']}", 'PYTHONPATH="$PYTHONPATH:/tmp/pt"' + extra
    else:
        mounts = ["-v", f"{(REPO / spec['context']).as_posix()}:/svc:ro"]
        workdir, python = "/svc", 'PYTHONPATH="$PYTHONPATH:/tmp/pt:/svc"' + extra
    if run(["docker", "run", "--rm", "--entrypoint", "sh", image, "-c", "command -v pip >/dev/null"]) == 0:
        install = f"{PIP} install -q --target /tmp/pt {packages} >/dev/null && "
    else:
        # L16.F.E: the runtime images have no pip: fetch the test packages with a throw-away pip into a host folder.
        folder = tempfile.mkdtemp(prefix="vq360-pt-")
        os.chmod(folder, 0o777)
        fetch = f"pip install -q --no-cache-dir --target /tmp/pt {packages} >/dev/null"
        code = run(["docker", "run", "--rm", "--entrypoint", "sh", "-v", f"{Path(folder).as_posix()}:/tmp/pt", TEST_BASE, "-c", fetch])
        if code:
            return code
        mounts = [*mounts, "-v", f"{Path(folder).as_posix()}:/tmp/pt:ro"]
        install = ""
    script = f"{install}{python} PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider {selected}"
    return run(["docker", "run", "--rm", "--entrypoint", "sh", *mounts, "-w", workdir, image, "-c", script])


def main(argv: list[str]) -> int:
    if not argv or argv[0] == "--list":
        print(", ".join(["library", *SERVICES]))
        return 0
    name = argv[0]
    if name == "library":
        return library()
    if name not in SERVICES:
        print(f"unknown service {name!r}; known: library, {', '.join(SERVICES)}")
        return 2
    return service(name)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
