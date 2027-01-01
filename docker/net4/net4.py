"""Isolated full VisionQuality AI 360 stack ("net4"), built only from tracked files.

It reuses the declarations of services/visionquality-frontend/deploy/l15c_stack.py (projects, compose overrides, health
waiting) and rewrites every name, port, subnet, volume and image so that nothing is shared with the running stacks
(l15c, QA, principal): projects `vq360-net4-*`, networks and volumes `vq360-net4-*`, loopback ports 9334/9643/...,
subnets 10.252.42.0/24 and 10.252.43.0/24, images tagged `:net4`, state under evidence/net4/state (git-ignored).
Secrets are generated into files and never printed. Only MS04's seed data is copied (read-only source mounts).

  python docker/net4/net4.py start        # everything, idempotent
  python docker/net4/net4.py build | network | init | seed | up [names] | accounts | status | verify | run FILE | down | stats
down never removes volumes, networks created outside Compose, or images. Standard library only (Python 3.11+).
"""
# ruff: noqa: E501

from __future__ import annotations

import importlib.util
import json
import os
import re
import secrets as _secrets
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DEPLOY = REPO / "services" / "visionquality-frontend" / "deploy"
PREFIX = os.environ.get("VQ360_PREFIX", "vq360-net4")  # project, network and volume prefix
OUT = Path(os.environ.get("VQ360_OUT_DIR", REPO / "evidence" / "net4"))
STATE = Path(os.environ.get("VQ360_STATE_DIR", OUT / "state"))
OVERRIDES = OUT / "overrides"
SUBNET = os.environ.get("VQ360_SUBNET_BASE", "10.252.42")  # three octets; the shared network is the next /24
_octets = SUBNET.split(".")
SHARED_SUBNET = f"{_octets[0]}.{_octets[1]}.{int(_octets[2]) + 1}.0/24"
# ports of the declarations in l15c_stack.py -> ports of this stack (loopback only)
PORTS = {
    "9234": os.environ.get("VQ360_PORT_MS07", "9334"),
    "9543": os.environ.get("VQ360_PORT_PORTAL", "9643"),
    "8453": os.environ.get("VQ360_PORT_MS01_GATEWAY", "8553"),
    "8129": os.environ.get("VQ360_PORT_MS02", "8229"),
    "8133": os.environ.get("VQ360_PORT_MS03", "8233"),
    "8134": os.environ.get("VQ360_PORT_MS04", "8234"),
    "5505": os.environ.get("VQ360_PORT_MLFLOW", "5605"),
    "9236": os.environ.get("VQ360_PORT_MS06", "9336"),
}
ISSUER = f"http://127.0.0.1:{PORTS['9234']}"
AUTH = f"{PREFIX}-auth"
TAG = os.environ.get("VQ360_IMAGE_TAG", "net4")
SERVICES_NET = f"{PREFIX}-services"
SEED_SOURCE = "vq360-l15c-bundle-ms04"  # read-only source of the MS04 qualified data (tracking DB, artifacts, registry)
SEED_TARGET = f"{PREFIX}-bundle-ms04"
# data inputs, mounted read-only: defaults are the author's local evidence tree (net4); deploy/vq360.py points them at artifacts/
MODELS_DIR = Path(os.environ.get("VQ360_MODELS_DIR", REPO / "evidence/ms02-l09/models"))
EVIDENCE_DIR = Path(os.environ.get("VQ360_EVIDENCE_DIR", REPO / "evidence"))
DATASETS_DIR = Path(os.environ.get("VQ360_DATASETS_DIR", REPO / "datasets"))
REPORTS_DIR = Path(os.environ.get("VQ360_REPORTS_DIR", REPO / "evidence/ms03-l06/reports"))
EXCLUDED_HASHES = Path(os.environ.get("VQ360_EXCLUDED_HASHES", REPO / "evidence/ms01-l11/excluded-sha256.txt"))
# Tracked copy next to this tool (no secret value inside): the evidence/ folder is not part of the delivery snapshot.
IDENTITIES = Path(__file__).resolve().parent / "technical-identities.json"

# L16.1: with VQ360_OBSERVABILITY=1 every API container reads the Prometheus scrape token (a bearer secret, never the
# users' JWT) from a read-only file; without it /metrics answers 404 (fail-closed). Project key -> API service names.
OBSERVABILITY = os.environ.get("VQ360_OBSERVABILITY") == "1"
METRIC_SERVICES = {
    "ms07": ["api"], "ms01": ["inspections"], "ms02": ["api"], "ms03": ["api"], "ms04-registry": ["api"],
    "ms05": ["api"], "ms06": ["assistant"],
}
METRICS_TOKEN = STATE / "secrets" / "metrics-token"

# docker build specs: tag, context (relative to repo), extra arguments
JWT = ["--build-context", f"jwt-contract={REPO / 'packages' / 'vq360-jwt-contract'}"]
BUILDS = [
    ("vq360-ms02-base:cpu", "docker/ms02-base", []),
    ("vq360-ms07:" + TAG, "services/ms07-authentication", ["--target", "runtime", *JWT]),
    ("visionquality360-data-engineering:" + TAG, "services/ms03-data-engineering", ["--target", "runtime", *JWT]),
    ("vq360-ms03-dvc:" + TAG, "services/ms03-data-engineering/dvc-tool", []),
    ("vq360-ms03-minio:" + TAG, "services/ms03-data-engineering/docker/minio", []),
    ("vq360-ms04-tracking:" + TAG, "services/ms04-ml-lifecycle", [*JWT]),
    (
        "vq360-ms04-registry:" + TAG,
        "services/ms04-ml-lifecycle",
        ["-f", "services/ms04-ml-lifecycle/Dockerfile.registry", *JWT],
    ),
    ("vq360-ms01:" + TAG, "services/ms01-inspection", [*JWT]),
    ("vq360-ms02:" + TAG, "services/ms02-computer-vision", ["--build-arg", "CPU_IMAGE=vq360-ms02-base:cpu", *JWT]),
    ("vq360-ms05:" + TAG, "services/ms05-quality-intelligence", ["--target", "runtime", *JWT]),
    ("vq360-ms06:" + TAG, "services/ms06-assistant", [*JWT]),
    ("vq360-frontend:" + TAG, "services/visionquality-frontend", []),
    (
        "vq360-studio-workbench:" + TAG,
        "services/visionquality-frontend/workbench",
        [
            "--build-arg",
            f"DATA_IMAGE=visionquality360-data-engineering:{TAG}",
            "--build-arg",
            f"DVC_IMAGE=vq360-ms03-dvc:{TAG}",
            "--build-arg",
            f"MS04_IMAGE=vq360-ms04-registry:{TAG}",
            "--build-arg",
            f"MS02_IMAGE=vq360-ms02:{TAG}",
            "--build-context",
            f"data-tools={REPO / 'services/ms03-data-engineering/tools'}",
            "--build-context",
            f"registry-tools={REPO / 'services/ms04-ml-lifecycle/tools'}",
        ],
    ),
]
# every locally built image name used by a Compose file -> its net4 name
RENAME = re.compile(r"^(vq360[-\w]*|visionquality360[-\w]*):[\w.]+$")


def load_l15c():
    spec = importlib.util.spec_from_file_location("l15c_stack", DEPLOY / "l15c_stack.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["l15c_stack"] = module
    spec.loader.exec_module(module)
    return module


def rewrite(text: str) -> str:
    for old, new in PORTS.items():
        text = text.replace(old, new)
    for old, new in (
        ("vq360-l15c-bundle-ms04", SEED_TARGET),
        ("vq360-l15c-services", SERVICES_NET),
        ("vq360-l15c-ms04-tracking", f"{PREFIX}-ms04-tracking"),
        ("vq360-l15b-verify-auth", AUTH),
        ("vq360-l15c-", f"{PREFIX}-"),
        ("vq360-l15b-verify", PREFIX),
        ("10.239.42", SUBNET),
    ):
        text = text.replace(old, new)
    return text


def patched():
    os.environ.setdefault("VQ_VERIFY_IMAGE", f"vq360-ms02:{TAG}")
    mod = load_l15c()
    mod.STATE = STATE.as_posix()
    mod.AUTH = AUTH
    mod.ISSUER = ISSUER
    mod.DETECTOR = False  # isolated/portable stacks never carry the author's exploratory detector (its weights are not in a clone)
    if os.environ.get("VQ360_ENABLE_DETECTOR") == "1":  # L15C.4 qualification only: the author's local detector, images tagged like the rest of this stack
        mod.DETECTOR, mod.DETECTOR_TAG = True, TAG
    mod.GATEWAY = f"{PREFIX}-gateway-gateway-1"
    original = mod.projects

    def override(name: str) -> str:
        OVERRIDES.mkdir(parents=True, exist_ok=True)
        target = OVERRIDES / name
        target.write_text(rewrite((DEPLOY / name).read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
        return target.as_posix()

    mod.override = override

    def projects():
        out = {}
        for key, spec in original().items():
            spec = {**spec, "env": {k: rewrite(str(v)) for k, v in spec["env"].items()}}
            spec["project"] = rewrite(spec["project"])
            spec["env"].update(L15C_SUBNET_BASE=SUBNET, VQ_SUBNET_BASE=SUBNET, VQ_AUTH_SUBNET=f"{SUBNET}.0/28", L15C_ISSUER=ISSUER)  # never the main stack's auth /26
            spec["env"].setdefault("MS07_IMAGE", f"vq360-ms07:{TAG}")
            spec["env"].update(
                MS02_RUNTIME_IMAGE=f"vq360-ms02:{TAG}",
                MS01_IMAGE=f"vq360-ms01:{TAG}",
                MS06_IMAGE=f"vq360-ms06:{TAG}",
                MS04_RUNTIME_IMAGE=f"vq360-ms04-registry:{TAG}",
                MS05_RUNTIME_IMAGE=f"vq360-ms05:{TAG}",
                MS06_ISSUER=ISSUER,
                MS06_PORT=PORTS["9236"],
            )
            if key == "ms01":
                spec["env"]["MS01_EXCLUDED_HASHES"] = EXCLUDED_HASHES.as_posix()
                spec["env"]["MS03_DATASETS_HOST_DIR"] = DATASETS_DIR.as_posix()
                spec["env"]["MS03_REPORTS_HOST_DIR"] = REPORTS_DIR.as_posix()
            if key == "ms02":
                spec["env"]["MS02_MODELS_DIR"] = MODELS_DIR.as_posix()
            if key == "portal":
                spec["env"]["VQ360_EXCLUDED_HASHES"] = EXCLUDED_HASHES.as_posix()
                spec["env"]["VQ360_BACKBONE"] = (MODELS_DIR / "resnet18-f37072fd.pth").as_posix()
            if key == "ms03":
                spec["env"]["MS03_DATASETS_HOST_DIR"] = DATASETS_DIR.as_posix()
                spec["env"]["MS03_REPORTS_HOST_DIR"] = REPORTS_DIR.as_posix()
                for name in (
                    "PIPELINE",
                    "GOLD",
                    "RESTORE",
                ):  # publisher/job inputs (profiles not started): never the author's evidence
                    if os.environ.get("L15C_PUBLISHER", "off") != "on":  # publisher on: keep the synthetic Silver/Gold roots
                        spec["env"][f"MS03_{name}_HOST_DIR"] = (
                            REPORTS_DIR.parent / "ms03-inputs" / name.lower()
                        ).as_posix()
                spec["env"]["MS03_PERSISTENCE_SECRETS_DIR"] = f"{STATE.as_posix()}/service-secrets/ms03"
            spec["files"] = [*spec["files"], images_override(mod, key, spec)]
            if OBSERVABILITY and key in METRIC_SERVICES:
                spec["files"].append(metrics_override(key))
            out[key] = spec
        return out

    mod.projects = projects
    return mod


def metrics_override(key: str) -> str:
    """Compose override giving the API containers of project `key` the scrape token (read-only) and its path."""
    lines = ["services:"]
    for name in METRIC_SERVICES[key]:
        lines += [
            f"  {name}:",
            "    environment:",
            "      VQ360_METRICS_TOKEN_FILE: /run/vq360-metrics/token",
            "    volumes:",
            f"      - {METRICS_TOKEN.as_posix()}:/run/vq360-metrics/token:ro",
        ]
    OVERRIDES.mkdir(parents=True, exist_ok=True)
    path = OVERRIDES / f"metrics-{key}.yaml"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path.as_posix()


def images_override(mod, key: str, spec: dict) -> str:
    """Rename every locally built image of the project to its net4 tag (resolved from the Compose config)."""
    base = {**spec, "files": [f for f in spec["files"] if not f.endswith(f"images-{key}.yaml")]}
    result = mod.compose(base, "config", "--format", "json")
    services = json.loads(result.stdout)["services"] if result.returncode == 0 else {}
    lines = ["services:"]
    for name, service in services.items():
        image = service.get("image", "")
        if RENAME.match(image) and ("build" in service or not image.startswith("vq360-ms03-minio")):
            repo = image.split(":")[0]
            lines.append(f"  {name}:\n    image: {repo}:{TAG}")
    if len(lines) == 1:
        lines = ["services: {}"]
    OVERRIDES.mkdir(parents=True, exist_ok=True)
    path = OVERRIDES / f"images-{key}.yaml"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path.as_posix()


def run(command: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(command, env={**os.environ, "MSYS_NO_PATHCONV": "1"}, **kwargs)


def reclaim(*paths: Path) -> None:
    """Give files written by a root container (-u 0) back to the host user: on Linux a bind mount keeps root ownership, on Docker Desktop for Windows it does not."""
    if os.name != "posix" or os.getuid() == 0:
        return
    for path in paths:
        if path.exists():
            run(["docker", "run", "--rm", "-u", "0", "--entrypoint", "chown", "-v", f"{path.as_posix()}:/p", f"vq360-ms07:{TAG}", "-R", f"{os.getuid()}:{os.getgid()}", "/p"], capture_output=True, text=True)


def build(selected: list[str]) -> int:
    for tag, context, extra in BUILDS:
        if selected and not any(item in tag for item in selected):
            continue
        print("build", tag, flush=True)
        result = run(
            ["docker", "build", "-q", "-t", tag, *extra, context],
            cwd=REPO,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if result.returncode:
            print(result.stderr[-1500:])
            return result.returncode
    return 0


def secret_value() -> str:
    return _secrets.token_urlsafe(32)


def write_secret(path: Path, value: str | None = None) -> str:
    if path.exists():
        return path.read_text(encoding="ascii").strip()
    value = value or secret_value()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="ascii", newline="")
    return value


def docker_ms07(
    *args: str, stdin: str | None = None, workdir_mounts: list[str] | None = None
) -> subprocess.CompletedProcess:
    mounts = [x for m in (workdir_mounts or []) for x in ("-v", m)]
    return run(
        ["docker", "run", "--rm", "-i", "-u", "0", "--network", "none", *mounts, f"vq360-ms07:{TAG}", *args],
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def protect_state() -> None:
    """DEP.3D: the state root holds the secrets and TLS keys. Several files stay 0644 on purpose (non-root service users read them
    through bind mounts), so the protection is the ROOT folder: 0700 on POSIX, owner and SYSTEM only on Windows. Children keep their
    modes: a container reads a bind-mounted file by its own inode, the host path is only traversed by the Docker daemon."""
    if os.name == "nt":
        user = os.environ.get("USERNAME", "")
        if user:
            run(["icacls", str(STATE), "/inheritance:r", "/grant:r", f"{user}:(OI)(CI)F", "SYSTEM:(OI)(CI)F"], capture_output=True)
    else:
        STATE.chmod(0o700)


def init() -> int:
    """Generate all secrets, TLS material and (once MS07 is up) the accounts and technical identities."""
    secrets_dir, tls, svc = STATE / "secrets", STATE / "tls", STATE / "service-secrets"
    for directory in (secrets_dir, tls / "ca", tls / "gateway", svc):
        directory.mkdir(parents=True, exist_ok=True)
    if not METRICS_TOKEN.exists():  # one bearer token shared by the scrapers: readable by the service users, never logged
        write_secret(METRICS_TOKEN)
        METRICS_TOKEN.chmod(0o644)
    if not (secrets_dir / "signing-key.pem").exists():
        result = run(
            [
                "docker",
                "run",
                "--rm",
                "-u",
                "0",
                "--entrypoint",
                "sh",
                "-v",
                f"{secrets_dir.as_posix()}:/out",
                f"vq360-ms07:{TAG}",
                "-c",
                "ms07 init-secrets --directory /out && chmod 0644 /out/*",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if result.returncode:
            print(result.stderr[-800:])
            return 1
    reclaim(secrets_dir)
    if not (tls / "gateway" / "gateway.pem").exists():
        result = run(
            [
                "docker",
                "run",
                "--rm",
                "-u",
                "0",
                "--entrypoint",
                "python",
                "-v",
                f"{DEPLOY / 'gen_local_tls.py'}:/tool.py:ro",
                "-v",
                f"{(tls / 'ca').as_posix()}:/ca",
                "-v",
                f"{(tls / 'gateway').as_posix()}:/out",
                f"vq360-ms07:{TAG}",
                "/tool.py",
                "--ca-dir",
                "/ca",
                "--out",
                "/out",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if result.returncode:
            print(result.stderr[-800:])
            return 1
    reclaim(tls / "gateway", tls / "ca")
    session = tls / "session"
    if not session.exists():
        # the generator needs a new directory under a mounted parent
        result = run(
            [
                "docker",
                "run",
                "--rm",
                "-u",
                "0",
                "--entrypoint",
                "sh",
                "-v",
                f"{tls.as_posix()}:/t",
                "-v",
                f"{(REPO / 'services/ms07-authentication/docker').as_posix()}:/scripts:ro",
                f"vq360-ms07:{TAG}",
                "-c",
                "python /scripts/init-session-tls.py /t/session && chmod -R a+rX /t/session",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if result.returncode:
            print(result.stderr[-800:])
            return 1
    reclaim(tls / "session")
    manifest = json.loads(IDENTITIES.read_text(encoding="utf-8"))
    for identity in manifest["identities"]:
        write_secret(secrets_dir / identity["secret_file"])
    write_secret(secrets_dir / "prefect-auth", "prefect:" + secret_value())
    for name in ("db-password", "db-admin-password", "minio-admin-password", "minio-app-password"):
        write_secret(svc / "ms03" / name)
    write_secret(svc / "ms03" / "minio-admin-user", "adm" + _secrets.token_hex(4))
    write_secret(svc / "ms03" / "minio-app-user", "app" + _secrets.token_hex(4))
    # the MS03 service secret is the svc-ms03-publication credential, also read from the session directory
    ms03 = (secrets_dir / "svc-ms03-publication").read_text(encoding="ascii").strip()
    for target in (session / "ms03-service-secret", svc / "ms03" / "ms03-service-secret"):
        target.write_text(ms03, encoding="ascii", newline="")
    for name in ("publisher.pem", "publisher-key.pem"):
        (svc / "ms03" / name).write_bytes((session / name).read_bytes())
    ca = (session / "ca.pem").read_bytes()
    for service, files in {
        "ms01": ["svc-ms01-workflow", "svc-ms01-models", "svc-ms01-vision"],
        "ms02": ["svc-ms02-registry"],
        "ms04": ["svc-ms04-governance"],
        "ms05": ["svc-ms05-quality", "svc-ms05-analytics", "prefect-auth"],
    }.items():
        for name in files:
            (svc / service / name).parent.mkdir(parents=True, exist_ok=True)
            (svc / service / name).write_bytes((secrets_dir / name).read_bytes())
        if service != "ms02":
            (svc / service / "ca.pem").write_bytes(ca)
    (svc / "ms04" / "ms04-introspection").write_bytes((secrets_dir / "svc-ms04-governance").read_bytes())
    for role in ("admin", "operator", "quality", "data", "ml", "viewer"):
        write_secret(secrets_dir / f"vq-{role}-password")
    protect_state()
    print("secrets and TLS material generated under", STATE.as_posix(), "(values not printed)")
    return 0


def provision_accounts() -> int:
    """After MS07 is up: administrator and role accounts, then the eight technical identities (secrets never printed)."""
    secrets_dir = STATE / "secrets"
    container = f"{PREFIX}-ms07-api-1"
    roles = {
        "operator": "operator",
        "quality": "quality_manager",
        "data": "data_engineer",
        "ml": "ml_engineer",
        "viewer": "viewer",
    }
    plan = {
        "admin": {"username": "vq-admin", "password": (secrets_dir / "vq-admin-password").read_text("ascii").strip()},
        "users": [
            {
                "username": f"vq-{key}",
                "role": role,
                "password": (secrets_dir / f"vq-{key}-password").read_text("ascii").strip(),
            }
            for key, role in roles.items()
        ],
    }
    import base64

    script = base64.b64encode((DEPLOY / "provision_identity.py").read_bytes()).decode("ascii")
    result = run(
        [
            "docker",
            "exec",
            "-i",
            container,
            "python",
            "-c",
            "import base64,sys; exec(base64.b64decode(sys.argv[1]))",
            script,
        ],
        input=json.dumps(plan),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    print(
        "accounts:",
        result.returncode,
        (result.stdout or result.stderr).strip()[-200:].replace(plan["admin"]["password"], "***"),
    )
    manifest = json.loads(IDENTITIES.read_text(encoding="utf-8"))
    for identity in manifest["identities"]:
        flags = [part for scope in identity["scopes"] for part in ("--scope", scope)]
        value = (secrets_dir / identity["secret_file"]).read_text("ascii").strip()
        created = run(
            [
                "docker",
                "exec",
                "-i",
                container,
                "ms07",
                "provision-service",
                identity["client_id"],
                "--secret-file",
                "/dev/stdin",
                "--audience",
                identity["audience"],
                *flags,
            ],
            input=value,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        print("identity", identity["client_id"], created.returncode)
        if created.returncode:
            print(created.stderr.strip()[-200:].replace(value, "***"))
    return 0


def seed() -> int:
    """Copy the qualified MS04 data (tracking DB, artifact store, governance DB) into new net4 volumes. Read-only sources."""
    for suffix in ("tracking", "artifacts", "governance"):
        source, target = f"{SEED_SOURCE}_{suffix}", f"{SEED_TARGET}_{suffix}"
        have = run(["docker", "volume", "inspect", source], capture_output=True).returncode == 0
        if not have:
            print("missing source volume", source)
            return 1
        run(["docker", "volume", "create", target], capture_output=True)
        empty = (
            run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "-v",
                    f"{target}:/t",
                    "--entrypoint",
                    "sh",
                    f"vq360-ms07:{TAG}",
                    "-c",
                    'test -z "$(ls -A /t)"',
                ],
                capture_output=True,
            ).returncode
            == 0
        )
        if not empty:
            print(target, "already seeded")
            continue
        result = run(
            [
                "docker",
                "run",
                "--rm",
                "-u",
                "0",
                "-v",
                f"{source}:/s:ro",
                "-v",
                f"{target}:/t",
                "--entrypoint",
                "sh",
                f"vq360-ms07:{TAG}",
                "-c",
                "cp -a /s/. /t/ && echo copied",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        print(target, result.stdout.strip() or result.stderr.strip()[-200:])
        reclaim(target)
    return 0


def run_in_gateway(script: Path, arguments: list[str], network: str = f"container:{PREFIX}-gateway-gateway-1") -> int:
    """Run a script inside the net4 gateway network namespace (HTTPS to 127.0.0.1:8443, CA and passwords mounted)."""
    # Linux keeps bind-mount ownership: the script must run as the host user to write /out (Docker Desktop for Windows maps it)
    host_user = ["--user", f"{os.getuid()}:{os.getgid()}"] if os.name == "posix" and os.getuid() != 0 else []
    command = [
        "docker",
        "run",
        "--rm",
        *host_user,
        "--network",
        network,
        "-e",
        "PYTHONDONTWRITEBYTECODE=1",
        *(["-e", f"VQ_ORIGIN={os.environ['VQ_ORIGIN']}"] if os.environ.get("VQ_ORIGIN") else []),
        "-v",
        f"{script.as_posix()}:/s/run.py:ro",
        "-v",
        f"{Path(__file__).parent.as_posix()}:/g:ro",
        "-v",
        f"{(STATE / 'secrets').as_posix()}:/s/secrets:ro",
        "-v",
        f"{(STATE / 'tls/gateway/ca.pem').as_posix()}:/s/ca.pem:ro",
        "-v",
        f"{DATASETS_DIR.as_posix()}:/ds:ro",
        "-v",
        f"{EVIDENCE_DIR.as_posix()}:/ev:ro",
        "-v",
        f"{OUT.as_posix()}:/out",
        "--entrypoint",
        "python",
        f"vq360-ms02:{TAG}",
        "/s/run.py",
        *arguments,
    ]
    return run(command).returncode


def start(mod) -> int:
    """One command, idempotent: build from tracked files, create network/secrets/volumes, start everything in order."""
    steps = [("build", lambda: build([])), ("init", init), ("seed", seed)]
    run(["docker", "network", "create", "--subnet", SHARED_SUBNET, SERVICES_NET], capture_output=True)
    for name, step in steps:
        code = step()
        if code:
            print("step failed:", name)
            return code
    print(json.dumps(mod.up(["ms07"], wait=True))[:300])
    marker = STATE / ".accounts-done"
    if not marker.exists():
        provision_accounts()
        marker.write_text("done", encoding="ascii")
    for group in (
        ["ms04-tracking", "ms04-registry", "ms03", "ms01", "ms02"],
        ["ms05"],
        ["ms06"],
        ["portal", "gateway"],
    ):
        result = mod.up(group, wait=True)
        print(
            json.dumps({k: v.get("returncode") for k, v in result.items()}),
            {k: v.get("not_ready") for k, v in result.items() if v.get("not_ready")},
        )
    print(
        f"portal: https://127.0.0.1:{PORTS['9543']}/  (CA: {(STATE / 'tls/ca/ca.pem').as_posix()}; account files in {(STATE / 'secrets').as_posix()})"
    )
    return 0


def main() -> int:
    command = sys.argv[1] if len(sys.argv) > 1 else "status"
    if command == "build":
        return build(sys.argv[2:])
    if command == "init":
        return init()
    if command == "seed":
        return seed()
    if command == "accounts":
        return provision_accounts()
    mod = patched()
    if command == "network":
        result = run(
            ["docker", "network", "create", "--subnet", SHARED_SUBNET, SERVICES_NET],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        print(result.stdout.strip() or result.stderr.strip())
        return 0
    if command == "start":
        return start(mod)
    if command == "up":
        names = sys.argv[2:]
        print(json.dumps(mod.up(names, wait=True), indent=1))
        return 0
    if command == "status":
        print(json.dumps(mod.check(), indent=1)[:4000])
        return 0
    if command == "down":
        print(json.dumps(mod.down(), indent=1))
        return 0
    if command == "run-internal":
        return run_in_gateway(Path(sys.argv[2]).resolve(), sys.argv[3:], SERVICES_NET)
    if command == "run":
        return run_in_gateway(Path(sys.argv[2]).resolve(), sys.argv[3:])
    if command == "verify":
        return mod.verify()
    if command == "stats":
        out = run(
            ["docker", "stats", "--no-stream", "--format", "{{.Name}} {{.CPUPerc}} {{.MemUsage}}"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        print("\n".join(line for line in out.stdout.splitlines() if PREFIX in line))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
