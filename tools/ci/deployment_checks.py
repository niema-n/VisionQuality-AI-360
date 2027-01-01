# ruff: noqa: E501
"""Static checks of the deployment assets, runnable locally and in CI (needs Docker and Git; starts no service).

  python tools/ci/deployment_checks.py

1. the Grafana dashboards are regenerated and must equal the tracked files;
2. Prometheus configuration, the 23 alert rules and their unit tests (promtool) and the Alertmanager configuration (amtool),
   with the tool images pinned by digest;
3. every metric used by dashboards and rules is declared by a service (observability/check_contract.py);
4. the optional observability Compose profile renders (`docker compose config`) with throw-away secrets.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PROMETHEUS = "prom/prometheus:v3.17.0@sha256:a6f2ddb4d32d78318cb4b13444db5bc15121785be19b74599ae1067a9a20761c"
ALERTMANAGER = "prom/alertmanager:v0.35.1@sha256:4e3d029e69c7f61dd53a2b31a3dc427a2b81736cffca185c0854075e07969e36"
FAILURES: list[str] = []


def step(name: str, command: list[str], **kwargs) -> None:
    print(f"== {name}", flush=True)
    result = subprocess.run(command, cwd=REPO, text=True, capture_output=True, **kwargs)
    print((result.stdout + result.stderr).strip()[-600:])
    if result.returncode:
        FAILURES.append(name)


def docker_tool(image: str, entrypoint: str, *arguments: str, extra: list[str] | None = None) -> list[str]:
    return ["docker", "run", "--rm", "-e", "MSYS_NO_PATHCONV=1", *(extra or []), "--entrypoint", entrypoint, image, *arguments]


def main() -> int:
    step("dashboards are generated", [sys.executable, "observability/grafana/build_dashboards.py"])
    step("generated dashboards equal the tracked files", ["git", "diff", "--exit-code", "--stat", "--", "observability/grafana/dashboards"])
    prometheus = f"{(REPO / 'observability' / 'prometheus').as_posix()}:/p:ro"
    with tempfile.TemporaryDirectory() as folder:
        token = Path(folder) / "token"
        token.write_text("x" * 40, encoding="ascii")
        step("promtool check config", docker_tool(PROMETHEUS, "/bin/promtool", "check", "config", "/etc/prometheus/prometheus.yml",
             extra=["-v", f"{prometheus.replace('/p:ro', '/etc/prometheus:ro')}", "-v", f"{token.as_posix()}:/run/vq360-metrics/token:ro"]))
    step("promtool check rules", docker_tool(PROMETHEUS, "/bin/promtool", "check", "rules", "/p/rules/vq360.rules.yml", extra=["-v", prometheus]))
    step("promtool test rules", docker_tool(PROMETHEUS, "/bin/promtool", "test", "rules", "/p/tests/vq360.rules.test.yml", extra=["-v", prometheus]))
    step("amtool check-config", docker_tool(ALERTMANAGER, "/bin/amtool", "check-config", "/a/alertmanager.yml",
         extra=["-v", f"{(REPO / 'observability' / 'alertmanager').as_posix()}:/a:ro"]))
    step("metric contract", [sys.executable, "observability/check_contract.py"])
    with tempfile.TemporaryDirectory() as folder:
        secret = Path(folder) / "secret"
        secret.write_text("y" * 40, encoding="ascii")
        environment = {
            **os.environ,  # keeps HOME / USERPROFILE so the Docker CLI finds its Compose plugin
            "VQ360_METRICS_TOKEN_FILE": secret.as_posix(), "VQ360_GRAFANA_SECRET_FILE": secret.as_posix(),
            "VQ360_SERVICES_NETWORK": "vq360-ci-services", "VQ360_AUTHORITY_CA_FILE": secret.as_posix(),
            "VQ360_OBS_SUBNET": "10.250.250.0/28", "VQ360_OBS_PROJECT": "vq360-ci-obs",
        }
        step("compose profile renders", ["docker", "compose", "-f", "observability/compose.yaml", "-f", "observability/compose.authority.yaml", "-f", "observability/compose.subnet.yaml", "config", "-q"], env=environment)
    print("FAILED:" if FAILURES else "all deployment checks passed", ", ".join(FAILURES))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
