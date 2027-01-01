"""Run the MS07 integration tests against a REAL PostgreSQL, exactly as CI does (also runnable locally).

  python tools/ci/ms07_postgres.py

It starts the PostgreSQL 17 service of `services/ms07-authentication/compose.yaml` in a throw-away Compose project
(`vq360ci-ms07`, its own network and volume, random secrets in a temporary folder), creates the isolated `ms07_test`
database, builds the `test` image from tracked files and runs the whole MS07 suite with MS07_REQUIRE_POSTGRES=1.

A skipped test is a failure: the PostgreSQL tests are mandatory, so a silent skip would hide a broken database setup.
The throw-away project is always removed (`down -v`). No running stack, volume or secret of the platform is used.
"""

# ruff: noqa: E501
from __future__ import annotations

import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
COMPOSE_FILE = REPO / "services" / "ms07-authentication" / "compose.yaml"
PROJECT = "vq360ci-ms07"
MINIMUM_PASSED = 30  # the suite has 37 PostgreSQL-backed tests; far fewer means tests were not collected


def verdict(output: str) -> tuple[bool, str]:
    """Read pytest's last summary line: green only if tests passed, none failed, errored or were skipped."""
    summary = ""
    for line in output.splitlines():
        if re.search(r"\b\d+ (passed|failed|error|errors|skipped)\b", line) and " in " in line:
            summary = line.strip().strip("=").strip()
    if not summary:
        return False, "no pytest summary found"
    counts = {name: int(number) for number, name in re.findall(r"(\d+) (passed|failed|errors?|skipped|deselected|xfailed|xpassed)", summary)}
    if counts.get("failed") or counts.get("error") or counts.get("errors"):
        return False, f"failures or errors: {summary}"
    if counts.get("skipped"):
        return False, f"skipped tests are not accepted for the PostgreSQL suite: {summary}"
    if counts.get("passed", 0) < MINIMUM_PASSED:
        return False, f"only {counts.get('passed', 0)} tests passed (expected at least {MINIMUM_PASSED}): {summary}"
    return True, summary


def compose(env: dict[str, str], *args: str, capture: bool = False, check: bool = True) -> subprocess.CompletedProcess[str]:
    command = ["docker", "compose", "-p", PROJECT, "-f", str(COMPOSE_FILE)]
    override = env.get("VQ360_CI_OVERRIDE")
    if override:  # optional, local only: a workstation whose Docker address pools are exhausted
        command += ["-f", override]
    command += ["--profile", "test", *args]
    return subprocess.run(command, cwd=REPO, env=env, text=True, check=check, capture_output=capture)


def main() -> int:
    folder = Path(tempfile.mkdtemp(prefix="vq360ci-ms07-"))
    try:
        for name in ("db-password", "db-admin-password"):
            (folder / name).write_text(secrets.token_urlsafe(32), encoding="utf-8")
        key = subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048"],
                             check=True, capture_output=True, text=True).stdout
        (folder / "signing-key.pem").write_text(key, encoding="utf-8")
        for name in ("db-password", "db-admin-password", "signing-key.pem"):
            (folder / name).chmod(0o644)  # read by the non-root container users; the folder is temporary and removed
        env = {**os.environ, "MS07_SECRETS_DIR": str(folder), "DOCKER_BUILDKIT": "1"}
        subnet = os.environ.get("VQ360_CI_SUBNET", "")
        if subnet:  # e.g. VQ360_CI_SUBNET=10.252.98.0/26 when Docker has no free address pool left (never needed on a CI runner)
            override = folder / "network-override.yaml"
            override.write_text(f"networks:\n  database:\n    ipam:\n      config:\n        - subnet: {subnet}\n", encoding="utf-8")
            env["VQ360_CI_OVERRIDE"] = str(override)
        compose(env, "up", "-d", "--wait", "db")
        compose(env, "exec", "-T", "db", "psql", "-U", "postgres", "-d", "postgres", "-v", "ON_ERROR_STOP=1",
                "-c", "CREATE DATABASE ms07_test OWNER ms07")
        compose(env, "build", "tests")
        result = compose(env, "run", "--rm", "--no-deps", "-e", "MS07_REQUIRE_POSTGRES=1", "tests", capture=True, check=False)
        output = result.stdout + result.stderr
        print(output)
        good, reason = verdict(output)
        if result.returncode != 0 and good:
            good, reason = False, f"the test container exited with {result.returncode}"
        print(("MS07 PostgreSQL suite: OK - " if good else "MS07 PostgreSQL suite: FAILED - ") + reason)
        return 0 if good else 1
    finally:
        compose({**os.environ, "MS07_SECRETS_DIR": str(folder), **({"VQ360_CI_OVERRIDE": str(folder / "network-override.yaml")} if os.environ.get("VQ360_CI_SUBNET") else {})}, "down", "-v", "--remove-orphans", check=False)
        shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
