# ruff: noqa: E501
"""Run the qualification scripts of docker/net4 inside the MAIN stack's gateway network namespace (read-only mounts).

  python docker/migration/qualify_main.py <script.py> [arguments]   # e.g. docker/net4/verify_services.py

Same scripts, main names: gateway container vq360-l15b-verify-gateway-gateway-1, state .state/vq360-l15b-verify,
services network vq360-l15c-services, image vq360-ms02:net7. Results are written to evidence/net7/.
"""

import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STATE = REPO / "services/visionquality-frontend/deploy/.state/vq360-l15b-verify"
OUT = Path(os.environ["VQ_QUALIFY_OUT"]) if os.environ.get("VQ_QUALIFY_OUT") else REPO / "evidence/net7"
GATEWAY = "vq360-l15b-verify-gateway-gateway-1"
SERVICES_NETWORK = "vq360-l15c-services"
IMAGE = os.environ.get("VQ_QUALIFY_IMAGE", "vq360-ms02:net7")


def run(script: Path, arguments: list[str], internal: bool = False) -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    command = [
        "docker",
        "run",
        "--rm",
        "--network",
        SERVICES_NETWORK if internal else f"container:{GATEWAY}",
        "-e",
        "PYTHONDONTWRITEBYTECODE=1",
        *(["-e", f"VQ_ORIGIN={os.environ['VQ_ORIGIN']}"] if os.environ.get("VQ_ORIGIN") else []),
        "-v",
        f"{script.as_posix()}:/s/run.py:ro",
        "-v",
        f"{(REPO / 'docker/net4').as_posix()}:/g:ro",
        "-v",
        f"{(STATE / 'secrets').as_posix()}:/s/secrets:ro",
        "-v",
        f"{(STATE / 'tls/gateway/ca.pem').as_posix()}:/s/ca.pem:ro",
        "-v",
        f"{(REPO / 'datasets').as_posix()}:/ds:ro",
        "-v",
        f"{(REPO / 'evidence').as_posix()}:/ev:ro",
        "-v",
        f"{OUT.as_posix()}:/out",
        "--entrypoint",
        "python",
        IMAGE,
        "/s/run.py",
        *arguments,
    ]
    return subprocess.run(command, env={**os.environ, "MSYS_NO_PATHCONV": "1"}).returncode


if __name__ == "__main__":
    sys.exit(run(Path(sys.argv[1]).resolve(), sys.argv[2:], internal="--internal" in sys.argv))
