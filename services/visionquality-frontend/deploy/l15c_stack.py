"""Reproducible control of the isolated l15c / l15b-verify stack (MS01-MS07, portal, gateway).

  check      Compare the declared Compose configuration of every project with the running containers (config-hash
             label) and audit every `*_ISSUER` variable of the running isolated containers. Read-only; exit 1 on drift.
  up [names] Apply the declaration in dependency order with `docker compose up -d --no-deps` (drifted services are
             recreated, volumes, networks and secrets are reused).
  down       Stop and remove the containers and project networks in reverse order. Never removes volumes.
  snapshot   Print a data fingerprint: volumes (name, creation time, file count), MS04 artifact file count and SQLite
             integrity, and record counts read through the gateway. Used to prove data survives a cold start.
  cold-start snapshot, down, up (waiting for health), snapshot again, then compare. Exit 1 if any datum changed.
  verify     Run verify_isolated_stack.py (portal journeys) inside the gateway network namespace.

The single source of the issuer is L15C_ISSUER (default http://127.0.0.1:9234). Nothing is built, pulled or deleted
except containers and project networks on `down`. Standard library only; run from any directory.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path

STATIC_VOLUMES = ("artifacts", "objects")
ISSUER = os.environ.get("L15C_ISSUER", "http://127.0.0.1:9234")
HERE = Path(__file__).resolve().parent
SERVICES = HERE.parent.parent
REPO = SERVICES.parent
STATE = (HERE / ".state" / "vq360-l15b-verify").as_posix()
AUTH = "vq360-l15b-verify-auth"
GATEWAY = "vq360-l15b-verify-gateway-gateway-1"
# Interpreter inside the verification image (the MS02 image puts its virtualenv first on PATH).
VQ_PYTHON = os.environ.get("VQ_PYTHON", "python")


def repo_path(*parts: str) -> str:
    return "/".join([REPO.as_posix(), *parts])


def override(name: str) -> str:
    return (HERE / name).as_posix()


# Images built from tracked files carry this tag (docker/migration/main_stack.py build); "legacy" keeps the tags
# declared by the Compose files (rollback). MS07 and the MinIO image are not rebuilt and keep their existing images.
IMAGE_TAG = os.environ.get("L15C_IMAGE_TAG", "net7")
# L15C.2D: the exploratory detector (MS02 /v1/detections + the portal's detection panel) ships in :net8 images of these
# two services only. L15C_DETECTOR=off is the rollback: net7 images, no detector mount, route absent.
DETECTOR = os.environ.get("L15C_DETECTOR", "on") != "off" and IMAGE_TAG != "legacy"
DETECTOR_TAG = "net8"
DETECTOR_SERVICES = {("ms02", "api"), ("portal", "frontend")}
DETECTOR_DIR = REPO / "evidence" / "ms02-l15c2d" / "detector"
# L15C.4C: the video module (MS02 tracking and spool, MS01 session persistence and recovery, MS05 video events,
# portal tracking panel and history) ships in :net9 images of these services. L15C_VIDEO=off is the rollback:
# net7 (MS01, MS05) and net8 (MS02, portal) images.
VIDEO = os.environ.get("L15C_VIDEO", "on") != "off" and IMAGE_TAG != "legacy"
VIDEO_TAG = "net9"
VIDEO_SERVICES = {
    ("ms01", "inspections"), ("ms02", "api"), ("portal", "frontend"),
    ("ms05", "api"), ("ms05", "worker"), ("ms05", "prefect"),
}


# L15ter.G: the experimental predictive-quality module (MS05 rule B2 or abstention, sealed synthetic bundle, Prefect,
# portal panel) ships in :net10 images of these services. L15C_PREDICTIVE=off is the rollback: net9 images.
PREDICTIVE = os.environ.get("L15C_PREDICTIVE", "on") != "off" and IMAGE_TAG != "legacy"
PREDICTIVE_TAG = "net10"
PREDICTIVE_SERVICES = {("ms05", "api"), ("ms05", "worker"), ("ms05", "prefect"), ("portal", "frontend")}


# L16.1B: observability. The seven API services ship in :net11 images (Prometheus /metrics) and the optional profile
# (Prometheus, Alertmanager, Grafana, cAdvisor, local alert sink) is the project "obs". L15C_OBSERVABILITY=off is the
# rollback: the seven APIs go back to their previous images and the profile is not declared (stop it with
# `docker compose -p vq360-l15c-obs down`, volumes kept).
OBSERVABILITY = os.environ.get("L15C_OBSERVABILITY", "on") != "off" and IMAGE_TAG != "legacy"
OBSERVABILITY_TAG = "net11"
# DEP.3A.2: security hardening. MS07 (API keys, migration 0005), MS02 (WebSocket revocation bound under 10 s) and the
# portal (404 fix, 2 s renewal) ship in :net12 images. L15C_SECURITY=off is the rollback: they go back to :net11 (dump
# api_keys and downgrade migration 0005 first, see docs/refactoring/dep3a2-report.md).
SECURITY = os.environ.get("L15C_SECURITY", "on") != "off" and IMAGE_TAG != "legacy"
SECURITY_TAG = "net12"
SECURITY_REPOSITORIES = ("vq360-ms02", "vq360-frontend")
# DEP.3C.C: MS05 exports the label-based performance metrics (coverage, confusion, abstentions) in :net13.
# L15C_MONITORING=off
# is the rollback (MS05 back to :net11; no schema change, nothing to downgrade).
MONITORING = os.environ.get("L15C_MONITORING", "on") != "off" and IMAGE_TAG != "legacy"
MONITORING_TAG = "net13"
MONITORING_REPOSITORIES = ("vq360-ms05",)
# DEP.3D.B: MS02 and MS06 ship in :net14 (Debian security updates, MS02 base pyarrow 26.0.1,
# MS06 Pillow 13.0.0 and pypdf 7.4.2). L15C_HARDENING=off is the rollback:
# MS02 goes back to :net12 and MS06 to :net11 (no schema change).
HARDENING = os.environ.get("L15C_HARDENING", "on") != "off" and IMAGE_TAG != "legacy"
HARDENING_TAG = "net14"
HARDENING_REPOSITORIES = ("vq360-ms02", "vq360-ms06")
# L16.F.C: MS02 (configurable stream limit, explicit saturation errors), MS06 (precompiled bytecode,
# classified PDF errors)
# and the portal (operational default source, labels, catalogue states) ship in :net15.
# L16.F.E: MS02 and MS06 lose system pip
# and the portal gets the BusyBox fix in :net16; L15C_FINISH_TAG=net15 is the exact rollback to the previous tag, and
# L15C_FINISH=off the older one (MS02/MS06 :net14, portal :net12). No schema change, nothing to downgrade.
FINISH = os.environ.get("L15C_FINISH", "on") != "off" and IMAGE_TAG != "legacy"
# L16.F.G: the portal "Publier" button reaches the HTTPS MS03 publisher through the gateway. The publisher is optional
# (compose profile `publication`): L15C_PUBLISHER=on starts it with the Silver/Gold roots of the synthetic set,
# otherwise the route answers 503 (fail closed) and the 24 permanent containers are unchanged.
PUBLISHER = os.environ.get("L15C_PUBLISHER", "off") == "on"
FINISH_TAG = os.environ.get("L15C_FINISH_TAG", "net16")
# L16.F.G: the portal alone moves to :net17 (limit notes, publication route).
# L15C_PORTAL_TAG=net16 is its exact rollback.
# CORR.1bis: the portal moves to :net19 (new overview dashboard). L15C_PORTAL_TAG=net17 is its exact rollback
# (also kept under the tag pre-corr1bis-20270101).
# FINAL: the portal (LOT A-C) and MS06 (LOT C assistant) move alone to :net20. Exact rollbacks:
# L15C_PORTAL_TAG=net19 and L15C_ASSISTANT_TAG=net16 (also kept under the tags pre-final-20270101).
PORTAL_TAG = os.environ.get("L15C_PORTAL_TAG", "net21")
ASSISTANT_TAG = os.environ.get("L15C_ASSISTANT_TAG", "net22")
FINISH_REPOSITORIES = ("vq360-ms02", "vq360-ms06", "vq360-frontend")
OBSERVABILITY_REPOSITORIES = (
    "vq360-ms01", "vq360-ms02", "visionquality360-data-engineering", "vq360-ms04-registry", "vq360-ms05", "vq360-ms06",
)
OBS_STATE = HERE / ".state" / "observability"
METRIC_SERVICES = {  # project key -> services that read the scrape token (fail-closed 404 without it)
    "ms07": ["api", "authority"], "ms04-registry": ["api"], "ms03": ["api"], "ms01": ["inspections"],
    "ms02": ["api"], "ms05": ["api"], "ms06": ["assistant"],
}
OBS_SUBNET = os.environ.get("L15C_OBS_SUBNET", "10.239.45.0/28")


def observability_secrets() -> tuple[Path, Path]:
    """Scrape token and Grafana admin password, generated once under the ignored state directory (never printed)."""
    OBS_STATE.mkdir(parents=True, exist_ok=True)
    token, grafana = OBS_STATE / "metrics-token", OBS_STATE / "grafana-admin"
    for path in (token, grafana):
        if not path.exists():
            path.write_text(secrets.token_urlsafe(32), encoding="ascii", newline="")
    return token, grafana


def metrics_override(key: str, token: Path) -> str:
    lines = ["services:"]
    for name in METRIC_SERVICES[key]:
        lines += [
            f"  {name}:",
            "    environment:",
            "      VQ360_METRICS_TOKEN_FILE: /run/vq360-metrics/token",
            "    volumes:",
            f"      - {token.as_posix()}:/run/vq360-metrics/token:ro",
        ]
    folder = HERE / ".state" / "overrides"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"metrics-{key}.yaml"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path.as_posix()


def detector_sha256() -> str:
    """SHA-256 of the served weights, from the manifest written when the artefact was copied (MS02 re-checks it)."""
    return json.loads((DETECTOR_DIR / "manifest.json").read_text(encoding="utf-8"))["files"]["best.bin"]


# Studio workbench: own tag, so it moves alone (net18: pyarrow 26.0.1) or rolls back alone (L15C_WORKBENCH_TAG=net7).
WORKBENCH_TAG = os.environ.get("L15C_WORKBENCH_TAG", "net18")
WORKBENCH_REPOSITORY = "vq360-studio-workbench"
KEEP_IMAGE_PROJECTS = {"ms07"}
KEEP_IMAGE_PREFIXES = ("vq360-ms03-minio",)
# Permanent services only: never migrations, initialisations, tests, enrolment or training jobs.
RESTART = {
    "ms07": ["db", "api", "authority"],
    "ms04-tracking": ["mlflow"],
    "ms04-registry": ["api"],
    "ms03": ["db", "object-storage", "api"],
    "ms01": ["inspections", "data", "gateway"],
    "ms02": ["api"],
    "ms05": ["api", "worker", "prefect"],
    "ms06": ["assistant"],
    "portal": ["frontend", "studio"],
    "gateway": ["gateway"],
}


def derived_overrides(key: str, spec: dict) -> list[str]:
    """Generated Compose overrides: image tags of built services and the restart policy of permanent ones."""
    folder = HERE / ".state" / "overrides"
    folder.mkdir(parents=True, exist_ok=True)
    files = []
    if IMAGE_TAG != "legacy" and key not in KEEP_IMAGE_PROJECTS:
        result = compose(spec, "config", "--format", "json")
        services = json.loads(result.stdout)["services"] if result.returncode == 0 else {}
        lines = ["services:"]
        for name, service in services.items():
            image = service.get("image", "")
            repository, _, tag = image.partition(":")
            if repository == WORKBENCH_REPOSITORY:
                wanted = WORKBENCH_TAG
            elif FINISH and repository in FINISH_REPOSITORIES:
                if repository == "vq360-frontend":
                    wanted = PORTAL_TAG
                elif repository == "vq360-ms06":
                    wanted = ASSISTANT_TAG
                else:
                    wanted = FINISH_TAG
            elif MONITORING and repository in MONITORING_REPOSITORIES:
                wanted = MONITORING_TAG
            elif HARDENING and repository in HARDENING_REPOSITORIES:
                wanted = HARDENING_TAG
            elif SECURITY and repository in SECURITY_REPOSITORIES:
                wanted = SECURITY_TAG
            elif OBSERVABILITY and repository in OBSERVABILITY_REPOSITORIES:
                wanted = OBSERVABILITY_TAG
            elif PREDICTIVE and (key, name) in PREDICTIVE_SERVICES:
                wanted = PREDICTIVE_TAG
            elif VIDEO and (key, name) in VIDEO_SERVICES:
                wanted = VIDEO_TAG
            else:
                wanted = DETECTOR_TAG if DETECTOR and (key, name) in DETECTOR_SERVICES else IMAGE_TAG
            if (
                repository.startswith(("vq360", "visionquality360"))
                and not repository.startswith(KEEP_IMAGE_PREFIXES)
                and tag != wanted
            ):
                lines.append(f"  {name}:\n    image: {repository}:{wanted}")
        path = folder / f"images-{key}.yaml"
        path.write_text("\n".join(lines if len(lines) > 1 else ["services: {}"]) + "\n", encoding="utf-8", newline="\n")
        files.append(path.as_posix())
    restart = folder / f"restart-{key}.yaml"
    restart.write_text(
        "\n".join(["services:", *[f"  {n}:\n    restart: unless-stopped" for n in RESTART[key]]]) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    files.append(restart.as_posix())
    return files


def projects() -> dict[str, dict]:
    """Declaration of every project, in start order. `up` None means every non-profile service."""
    declared = declarations()
    result = {key: {**spec, "files": [*spec["files"], *derived_overrides(key, spec)]} for key, spec in declared.items()}
    if DETECTOR and "ms02" in result:
        # Main stack only, never `declarations()` (reused by the portable launcher, whose clones lack the artefact).
        ms02 = result["ms02"]
        ms02["files"] = [*ms02["files"], override("compose.ms02-detector-l15c.yaml")]
        ms02["env"] = {**ms02["env"], "MS02_DETECTOR_HOST_DIR": DETECTOR_DIR.as_posix(),
                       "MS02_DETECTOR_SHA256": detector_sha256()}
    if OBSERVABILITY:
        token, grafana = observability_secrets()
        for key in METRIC_SERVICES:
            result[key]["files"] = [*result[key]["files"], metrics_override(key, token)]
        ms07_tag = SECURITY_TAG if SECURITY else OBSERVABILITY_TAG
        result["ms07"]["env"] = {**result["ms07"]["env"], "MS07_IMAGE": f"vq360-ms07:{ms07_tag}"}
        result["obs"] = dict(
            project="vq360-l15c-obs",
            cwd=REPO / "observability",
            files=["compose.yaml", "compose.authority.yaml", "compose.subnet.yaml"],
            up=None,
            env=dict(
                VQ360_OBS_PROJECT="vq360-l15c-obs",
                VQ360_METRICS_TOKEN_FILE=token.as_posix(),
                VQ360_GRAFANA_SECRET_FILE=grafana.as_posix(),
                VQ360_SERVICES_NETWORK="vq360-l15c-services",
                VQ360_AUTHORITY_CA_FILE=f"{STATE}/tls/session/ca.pem",
                VQ360_OBS_SUBNET=OBS_SUBNET,
            ),
        )
    return result


def declarations() -> dict[str, dict]:
    return {
        "ms07": dict(
            project="vq360-l15b-verify-ms07",
            cwd=SERVICES / "ms07-authentication",
            files=["compose.yaml", override("compose.ms07.yaml"), override("compose.ms07-l15c-shared.yaml")],
            up=None,
            profiles=["authority"],
            env=dict(
                MS07_IMAGE="vq360-ms07:l15b",
                VQ_SUBNET_BASE="10.239.42",
                VQ_AUTH_SUBNET=os.environ.get("L15C_AUTH_SUBNET", "10.239.46.0/26"),
                MS07_HOST_PORT="9234",
                MS07_ISSUER=ISSUER,
                MS07_SECRETS_DIR=f"{STATE}/secrets",
                VQ360_SESSION_SECRETS_DIR=f"{STATE}/tls/session",
                VQ360_AUTH_NETWORK=AUTH,
            ),
        ),
        "ms04-tracking": dict(
            project="vq360-l15c-ms04-track",
            cwd=SERVICES / "ms04-ml-lifecycle",
            files=["compose.yaml", override("compose.ms04-tracking-l15c.yaml")],
            up=None,
            env=dict(MS04_TRACKING_PORT="5505"),
        ),
        "ms04-registry": dict(
            project="vq360-l15c-ms04-registry",
            cwd=SERVICES / "ms04-ml-lifecycle",
            files=["registry.compose.yaml", override("compose.ms04-registry-l15c.yaml")],
            up=None,
            env=dict(
                MS04_RUNTIME_IMAGE=os.environ.get("MS04_RUNTIME_IMAGE", "vq360-ms04-registry:l16"),
                MS04_SECRETS_DIR=f"{STATE}/service-secrets/ms04",
                MS04_HOST_PORT="8134",
                MS04_TRACKING_NETWORK="vq360-l15c-ms04-tracking",
                VQ360_AUTH_NETWORK=AUTH,
            ),
        ),
        "ms03": dict(
            project="vq360-l15c-ms03",
            cwd=SERVICES / "ms03-data-engineering",
            files=["compose.persistence.yaml", override("compose.ms03-l15c.yaml")],
            up=None,
            profiles=["publication"] if PUBLISHER else [],
            env=dict(
                **(dict(MS03_PIPELINE_HOST_DIR=repo_path("evidence/l165b/silver"),
                        MS03_GOLD_HOST_DIR=repo_path("evidence/l165b/gold")) if PUBLISHER else {}),
                MS03_DATASETS_HOST_DIR=repo_path("datasets"),
                MS03_REPORTS_HOST_DIR=repo_path("evidence/ms03-l06/reports"),
                MS03_CONFIG_HOST_DIR=repo_path("services/ms03-data-engineering/config"),
                MS03_PERSISTENCE_SECRETS_DIR=f"{STATE}/service-secrets/ms03",
                VQ360_SESSION_SECRETS_DIR=f"{STATE}/tls/session",
                MS03_PERSISTENCE_PORT="8133",
                VQ360_AUTH_NETWORK=AUTH,
            ),
        ),
        "ms01": dict(
            project="vq360-l15c-ms01",
            cwd=SERVICES / "ms01-inspection",
            files=["compose.yaml", override("compose.ms01-l15c.yaml")],
            up=None,
            env=dict(
                MS01_IMAGE="vq360-ms01:l12bis",
                MS01_SECRETS_DIR=f"{STATE}/service-secrets/ms01",
                MS01_EXCLUDED_HASHES=repo_path("evidence/ms01-l11/excluded-sha256.txt"),
                MS03_CONFIG_HOST_DIR=repo_path("services/ms03-data-engineering/config"),
                MS03_REPORTS_HOST_DIR=repo_path("evidence/ms03-l06/reports"),
                MS01_GATEWAY_CERT_DIR=f"{STATE}/tls/gateway",
                MS01_GATEWAY_PORT="8453",
                VQ360_AUTH_NETWORK=AUTH,
            ),
        ),
        "ms02": dict(
            project="vq360-l15c-ms02",
            cwd=SERVICES / "ms02-computer-vision",
            # registry.compose.yaml makes MS02 report the MS04 registry identity of the model it serves; MS01 refuses
            # the provenance of a result without it (invalid_inference_provenance).
            files=["compose.yaml", "registry.compose.yaml", override("compose.ms02-l15c.yaml")],
            up=None,
            env=dict(
                MS02_RUNTIME_IMAGE=os.environ.get("MS02_RUNTIME_IMAGE", "vq360-ms02:l15"),
                MS02_HOST_PORT="8129",
                MS02_REGISTRY_SECRET_FILE=f"{STATE}/service-secrets/ms02/svc-ms02-registry",
                VQ360_AUTH_NETWORK=AUTH,
            ),
        ),
        "ms05": dict(
            project="vq360-l15c-ms05",
            cwd=SERVICES / "ms05-quality-intelligence",
            files=["compose.yaml", override("compose.ms05-l15c.yaml")],
            up=None,
            env=dict(MS05_SECRETS_DIR=f"{STATE}/service-secrets/ms05", VQ360_AUTH_NETWORK=AUTH),
        ),
        "ms06": dict(
            project="vq360-l15b-verify-ms06",
            cwd=SERVICES / "ms06-assistant",
            files=["compose.yaml", override("compose.ms06.yaml")],
            up=None,
            env=dict(
                MS06_IMAGE=os.environ.get("MS06_IMAGE", "vq360-ms06:l16"),
                MS06_PORT="9236",
                VQ_SUBNET_BASE="10.239.42",
                VQ360_AUTH_NETWORK=AUTH,
            ),
        ),
        "portal": dict(
            project="vq360-l15b-verify-portal",
            cwd=SERVICES / "visionquality-frontend",
            files=["compose.yaml", override("compose.portal-l15c-shared.yaml")],
            up=None,
            env=dict(VQ360_AUTH_NETWORK=AUTH),
        ),
        "gateway": dict(
            project="vq360-l15b-verify-gateway",
            cwd=HERE,
            files=["compose.gateway.yaml", override("compose.gateway-l15c-shared.yaml")],
            up=None,
            env=dict(
                VQ360_AUTH_NETWORK=AUTH,
                VQ_TLS_DIR=f"{STATE}/tls/gateway",
                VQ_GATEWAY_PORT="9543",
                VQ_SUBNET_BASE="10.239.42",
            ),
        ),
    }


def compose(spec: dict, *args: str) -> subprocess.CompletedProcess:
    command = ["docker", "compose", "-p", spec["project"]]
    for file in spec["files"]:
        command += ["-f", file]
    for profile in spec.get("profiles", []):
        command += ["--profile", profile]
    environment = {**os.environ, "MSYS_NO_PATHCONV": "1", "L15C_ISSUER": ISSUER, **spec["env"]}
    return subprocess.run([*command, *args], cwd=spec["cwd"], env=environment, capture_output=True, text=True)


def services_of(spec: dict) -> list[str]:
    if spec["up"] is not None:
        return list(spec["up"])
    result = compose(spec, "config", "--services")
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[:300])
    return result.stdout.split()


def container_ids(project: str, service: str, *, all_states: bool = False) -> list[str]:
    command = [
        "docker",
        "ps",
        "-q",
        "--filter",
        f"label=com.docker.compose.project={project}",
        "--filter",
        f"label=com.docker.compose.service={service}",
    ]
    if all_states:
        command.insert(2, "-a")
    return subprocess.run(command, capture_output=True, text=True).stdout.split()


def running_hash(project: str, service: str) -> str | None:
    ids = container_ids(project, service, all_states=True)
    if not ids:
        return None
    label = subprocess.run(
        ["docker", "inspect", ids[0], "--format", '{{index .Config.Labels "com.docker.compose.config-hash"}}'],
        capture_output=True,
        text=True,
    )
    return label.stdout.strip() or None


def declared_issuers(spec: dict) -> dict[str, dict[str, str]]:
    result = compose(spec, "config", "--format", "json")
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[:300])
    return {
        name: {k: v for k, v in (service.get("environment") or {}).items() if k.endswith("ISSUER")}
        for name, service in json.loads(result.stdout)["services"].items()
    }


def check() -> dict:
    report: dict = {"issuer": ISSUER, "services": {}, "issuer_audit": {}, "ok": True}
    for key, spec in projects().items():
        try:
            declared = declared_issuers(spec)
            hashes = dict(
                line.split() for line in compose(spec, "config", "--hash", "*").stdout.splitlines() if line.strip()
            )
            names = services_of(spec)
        except (RuntimeError, ValueError, KeyError) as error:
            report["services"][key] = {"error": str(error)}
            report["ok"] = False
            continue
        for service in names:
            wrong = {k: v for k, v in declared.get(service, {}).items() if v != ISSUER}
            current = running_hash(spec["project"], service)
            state = "MISSING" if current is None else "OK" if current == hashes.get(service) else "DRIFT"
            entry = {"state": state, "declared_issuer_mismatch": wrong}
            # a restart policy hides crash loops: report them instead of letting them pass silently
            for container in container_ids(spec["project"], service):
                info = subprocess.run(
                    ["docker", "inspect", container, "--format", "{{.State.Status}} {{.RestartCount}}"],
                    capture_output=True,
                    text=True,
                ).stdout.split()
                if len(info) == 2:
                    entry["container_state"], entry["restart_count"] = info[0], int(info[1])
                    if info[0] == "restarting" or int(info[1]) > 5:
                        entry["state"] = "RESTART_LOOP"
            report["services"][f"{key}/{service}"] = entry
            report["ok"] &= entry["state"] == "OK" and not wrong
    running = subprocess.run(["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True).stdout.split()
    for name in sorted(n for n in running if n.startswith(("vq360-l15b-verify-", "vq360-l15c-"))):
        env = subprocess.run(
            ["docker", "inspect", name, "--format", "{{range .Config.Env}}{{println .}}{{end}}"],
            capture_output=True,
            text=True,
        ).stdout.splitlines()
        found = {line.split("=", 1)[0]: line.split("=", 1)[1] for line in env if "ISSUER" in line.split("=", 1)[0]}
        if found:
            report["issuer_audit"][name] = {k: ("ok" if v == ISSUER else v) for k, v in found.items()}
            report["ok"] &= all(v == ISSUER for v in found.values())
    return report


def wait_healthy(project: str, seconds: int = 240) -> list[str]:
    """Names of containers of the project that are not running healthy (or exited 0 for one-shot jobs) in time."""
    deadline = time.monotonic() + seconds
    while True:
        rows = subprocess.run(
            [
                "docker",
                "ps",
                "-a",
                "--filter",
                f"label=com.docker.compose.project={project}",
                "--format",
                "{{.Names}}|{{.State}}|{{.Status}}",
            ],
            capture_output=True,
            text=True,
        ).stdout.splitlines()
        bad = []
        for row in rows:
            name, state, status = row.split("|", 2)
            done = (state == "exited" and "(0)" in status) or (
                state == "running" and "unhealthy" not in status and "starting" not in status
            )
            if not done:
                bad.append(name)
        if not bad or time.monotonic() > deadline:
            return bad
        time.sleep(3)


def sync_gateway_session_ca() -> None:
    """Gateways verify the HTTPS publisher against the session CA (public certificate) read from their TLS directory."""
    source, target = Path(STATE) / "tls/session/ca.pem", Path(STATE) / "tls/gateway/session-ca.pem"
    if source.is_file() and (not target.is_file() or target.read_bytes() != source.read_bytes()):
        target.write_bytes(source.read_bytes())


def up(selected: list[str], wait: bool = False) -> dict:
    out = {}
    sync_gateway_session_ca()
    for key, spec in projects().items():
        if selected and key not in selected:
            continue
        result = compose(spec, "up", "-d", *services_of(spec))
        out[key] = {"returncode": result.returncode, "tail": (result.stderr or result.stdout).strip().splitlines()[-3:]}
        if result.returncode:
            break
        if wait:
            out[key]["not_ready"] = wait_healthy(spec["project"])
            if out[key]["not_ready"]:
                out[key]["returncode"] = 1
                break
    return out


def down() -> dict:
    out = {}
    for key, spec in reversed(list(projects().items())):
        result = compose(spec, "down", "--remove-orphans")
        out[key] = {"returncode": result.returncode, "tail": (result.stderr or result.stdout).strip().splitlines()[-2:]}
    return out


def verify() -> int:
    secrets, tls = f"{STATE}/secrets", f"{STATE}/tls/gateway/ca.pem"
    command = [
        "docker",
        "run",
        "--rm",
        "--network",
        f"container:{GATEWAY}",
        "-v",
        f"{HERE / 'verify_isolated_stack.py'}:/s/v.py:ro",
        "-v",
        f"{secrets}:/s/secrets:ro",
        "-v",
        f"{tls}:/s/ca.pem:ro",
        "--entrypoint",
        VQ_PYTHON,
        os.environ.get("VQ_VERIFY_IMAGE", "vq360-ms02:l15"),
        "/s/v.py",
    ]
    return subprocess.run(command, env={**os.environ, "MSYS_NO_PATHCONV": "1"}).returncode


def fixtures(arguments: list[str]) -> int:
    """Run tests/browser_fixtures.py in the gateway namespace; proofs are written to `evidence/` under the repo."""
    out = REPO / "evidence" / "ms00-l15" / "browser-fixtures"
    out.mkdir(parents=True, exist_ok=True)
    script = SERVICES / "visionquality-frontend" / "tests" / "browser_fixtures.py"
    command = ["docker", "run", "--rm", "--network", f"container:{GATEWAY}",
               "-v", f"{script}:/s/f.py:ro", "-v", f"{STATE}/secrets:/s/secrets:ro",
               "-v", f"{STATE}/tls/gateway/ca.pem:/s/ca.pem:ro", "-v", f"{REPO / 'datasets' / 'bottle' / 'test'}:/i:ro",
               "-v", f"{out.as_posix()}:/o", "--entrypoint", VQ_PYTHON,
               os.environ.get("VQ_VERIFY_IMAGE", "vq360-ms02:l15"), "/s/f.py", *arguments]  # fmt: skip
    return subprocess.run(command, env={**os.environ, "MSYS_NO_PATHCONV": "1"}).returncode


def snapshot() -> dict:
    """Fingerprint the persistent data. Read-only: volumes are mounted read-only in throwaway containers."""
    image = os.environ.get("VQ_VERIFY_IMAGE", "vq360-ms02:l15")
    names = subprocess.run(["docker", "volume", "ls", "-q"], capture_output=True, text=True).stdout.split()
    volumes = {}
    for volume in sorted(n for n in names if n.startswith(("vq360-l15c-", "vq360-l15b-verify-"))):
        created = subprocess.run(
            ["docker", "volume", "inspect", volume, "--format", "{{.CreatedAt}}"], capture_output=True, text=True
        ).stdout.strip()
        files = None
        if volume.endswith(
            STATIC_VOLUMES
        ):  # database and engine-state volumes change legitimately; MinIO .minio.sys is internal state
            count = subprocess.run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--user",
                    "0",
                    "-v",
                    f"{volume}:/v:ro",
                    "--entrypoint",
                    "sh",
                    image,
                    "-c",
                    "find /v -type f -not -path '*/.minio.sys/*' | wc -l",
                ],
                capture_output=True,
                text=True,
            ).stdout.strip()
            files = int(count or -1)
        volumes[volume] = {"created": created, "files": files}
    return {"volumes": volumes, "ms04_artifacts": artifacts()}


ARTIFACT_CHECK = r"""
import glob, hashlib, json, os, sqlite3
manifest = json.load(open("/m/ms04-volume-manifest.json"))
bad = [f["path"] for f in manifest["artifact_files"]
       if not os.path.isfile("/a/" + f["path"])
       or hashlib.sha256(open("/a/" + f["path"], "rb").read()).hexdigest() != f["sha256"]]
checks = {}
for name, folder in (("tracking", "/t"), ("governance", "/g")):
    for db in glob.glob(folder + "/**/*.db", recursive=True):
        con = sqlite3.connect("file:" + db + "?mode=ro&immutable=1", uri=True)
        checks[name] = con.execute("PRAGMA quick_check").fetchone()[0]
print(json.dumps({"files": len(manifest["artifact_files"]), "mismatched": len(bad), "first_bad": bad[:3],
                  "quick_check": checks}))
"""


def artifacts() -> dict:
    """Verify the restored MS04 artifact files against the SHA-256 manifest and run SQLite quick checks."""
    manifest = REPO / "evidence" / "ms00-l15" / "isolated-bundle"
    command = [
        "docker",
        "run",
        "--rm",
        "--user",
        "0",
        "-v",
        "vq360-l15c-bundle-ms04_artifacts:/a:ro",
        "-v",
        "vq360-l15c-bundle-ms04_tracking:/t:ro",
        "-v",
        "vq360-l15c-bundle-ms04_governance:/g:ro",
        "-v",
        f"{manifest.as_posix()}:/m:ro",
        "--entrypoint",
        VQ_PYTHON,
        os.environ.get("VQ_VERIFY_IMAGE", "vq360-ms02:l15"),
        "-c",
        ARTIFACT_CHECK,
    ]
    result = subprocess.run(command, env={**os.environ, "MSYS_NO_PATHCONV": "1"}, capture_output=True, text=True)
    return json.loads(result.stdout) if result.returncode == 0 else {"error": result.stderr.strip()[-200:]}


def counts(marker: bool = False) -> dict:
    """Record counts through the gateway (run inside its network namespace by verify_isolated_stack.py --counts)."""
    command = [
        "docker",
        "run",
        "--rm",
        "--network",
        f"container:{GATEWAY}",
        "-v",
        f"{HERE / 'verify_isolated_stack.py'}:/s/v.py:ro",
        "-v",
        f"{STATE}/secrets:/s/secrets:ro",
        "-v",
        f"{STATE}/tls/gateway/ca.pem:/s/ca.pem:ro",
        "--entrypoint",
        VQ_PYTHON,
        os.environ.get("VQ_VERIFY_IMAGE", "vq360-ms02:l15"),
        "/s/v.py",
        "--marker" if marker else "--counts",
    ]
    result = subprocess.run(command, env={**os.environ, "MSYS_NO_PATHCONV": "1"}, capture_output=True, text=True)
    return json.loads(result.stdout) if result.returncode == 0 else {"error": result.stderr.strip()[-200:]}


def cold_start() -> dict:
    marker = counts(marker=True)
    before = {**snapshot(), "records": counts()}
    stopped = down()
    started = up([], wait=True)
    time.sleep(10)
    after = {**snapshot(), "records": counts()}
    changed = {}
    for side in (before, after):
        quick = set(side["ms04_artifacts"].get("quick_check", {}).values()) - {"ok"}
        if side["ms04_artifacts"].get("mismatched") != 0 or quick:
            changed.setdefault("ms04_artifacts", []).append(side["ms04_artifacts"])
    for volume, now in after["volumes"].items():
        was = before["volumes"].get(volume)
        if was is None or was["created"] != now["created"] or was["files"] != now["files"]:
            changed[volume] = {"before": was, "after": now}
    if before["records"] != after["records"]:
        changed["records"] = {"before": before["records"], "after": after["records"]}
    return {
        "marker": marker.get("marker"),
        "down": stopped,
        "up": started,
        "before": before,
        "after": after,
        "changed": changed,
        "ok": not changed and all(v["returncode"] == 0 for v in {**stopped, **started}.values()),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=["check", "up", "down", "snapshot", "cold-start", "verify", "fixtures"])
    parser.add_argument("projects", nargs="*")
    args, extra = parser.parse_known_args()
    if extra and args.command != "fixtures":
        parser.error(f"unrecognized arguments: {extra}")
    if args.command == "verify":
        return verify()
    if args.command == "fixtures":
        return fixtures([*args.projects, *extra])
    report = {"check": check, "down": down, "snapshot": snapshot, "cold-start": cold_start}.get(
        args.command, lambda: up(args.projects)
    )()
    print(json.dumps(report, indent=1))
    ok = (
        report["ok"]
        if "ok" in report
        else all(v.get("returncode", 0) == 0 for v in report.values() if isinstance(v, dict))
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
