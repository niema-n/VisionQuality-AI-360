# ruff: noqa: E501
"""VisionQuality AI 360 - portable launcher (Windows, Linux, macOS with Docker). Standard library only, Python 3.11+.

  python deploy/vq360.py doctor                         # checks, nothing is started
  python deploy/vq360.py start [--profile demo|full] [--allow-missing-artifacts] [--no-build] [--with-assistant] [--with-observability]
  python deploy/vq360.py stop                           # stops the containers, keeps every volume
  python deploy/vq360.py status
  python deploy/vq360.py artifacts verify|import <folder>
  python deploy/vq360.py ollama                         # optional assistant model, checked against the pinned digest

Settings come from `.env` (copy `.env.example`) or VQ360_* environment variables. Nothing here reads the author's local
files: secrets and TLS material are generated at first start under VQ360_STATE_DIR, images are built from tracked files,
real-inference artifacts are verified by SHA-256 (artifacts/manifest.json). This launcher reuses the isolated-stack engine
(docker/net4/net4.py), which in turn reuses the declarations of services/visionquality-frontend/deploy/l15c_stack.py.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import platform
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MANIFEST = REPO / "artifacts" / "manifest.json"

DEFAULTS = {
    "VQ360_PROFILE": "demo",
    "VQ360_PREFIX": "vq360app",
    "VQ360_IMAGE_TAG": "local",
    "VQ360_STATE_DIR": ".vq360/state",
    "VQ360_ARTIFACTS_DIR": "artifacts",
    "VQ360_SUBNET_BASE": "10.248.42",
    "VQ360_ASSISTANT": "auto",
    "VQ360_PORT_PORTAL": "9743",
    "VQ360_PORT_MS07": "9734",
    "VQ360_PORT_MS01_GATEWAY": "8753",
    "VQ360_PORT_MS02": "8729",
    "VQ360_PORT_MS03": "8733",
    "VQ360_PORT_MS04": "8734",
    "VQ360_PORT_MLFLOW": "5705",
    "VQ360_PORT_MS06": "9736",
    "VQ360_PORT_GRAFANA": "3300",
}
# services of each profile, in dependency order; `portal` in demo is the web front end only (no training workbench)
PROFILES = {
    "demo": {
        "projects": ["ms07", "ms04-tracking", "ms04-registry", "ms02", "ms01", "portal", "gateway"],
        "ports": ["PORTAL", "MS07", "MS01_GATEWAY", "MS02", "MS04", "MLFLOW"],
        "ram_gb": 4.0,
        "disk_gb": 15.0,
        "builds": [
            "vq360-ms02-base",
            "vq360-ms07",
            "visionquality360-data-engineering",
            "vq360-ms04-tracking",
            "vq360-ms04-registry",
            "vq360-ms01",
            "vq360-ms02:",
            "vq360-frontend",
        ],
    },
    "full": {
        "projects": [
            "ms07",
            "ms04-tracking",
            "ms04-registry",
            "ms03",
            "ms01",
            "ms02",
            "ms05",
            "ms06",
            "portal",
            "gateway",
        ],
        "ports": ["PORTAL", "MS07", "MS01_GATEWAY", "MS02", "MS03", "MS04", "MLFLOW", "MS06"],
        "ram_gb": 6.0,
        "disk_gb": 25.0,
        "builds": [],
    },
}
NEEDS_MODELS = {"ms02", "ms04-tracking", "ms04-registry"}


def read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def config(profile: str | None = None) -> dict[str, str]:
    cfg = {**DEFAULTS, **read_env_file(REPO / ".env")}
    cfg.update({k: v for k, v in os.environ.items() if k.startswith("VQ360_")})
    if profile:
        cfg["VQ360_PROFILE"] = profile
    if cfg["VQ360_PROFILE"] not in PROFILES:
        raise SystemExit(f"Unknown profile {cfg['VQ360_PROFILE']!r}: use demo or full")
    return cfg


def path_of(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else REPO / path


def engine(cfg: dict[str, str]):
    """Load docker/net4/net4.py configured for this deployment (it reads VQ360_* when imported)."""
    state, artifacts = path_of(cfg["VQ360_STATE_DIR"]), path_of(cfg["VQ360_ARTIFACTS_DIR"])
    os.environ.update({k: v for k, v in cfg.items() if k.startswith("VQ360_")})
    os.environ.update(
        {
            "VQ360_STATE_DIR": state.as_posix(),
            "VQ360_OUT_DIR": state.parent.as_posix(),
            "VQ360_MODELS_DIR": (artifacts / "models").as_posix(),
            "VQ360_EXCLUDED_HASHES": (artifacts / "excluded-sha256.txt").as_posix(),
            "VQ360_DATASETS_DIR": cfg.get("VQ360_DATASETS_DIR") or (artifacts / "datasets").as_posix(),
            "VQ360_REPORTS_DIR": (artifacts / "reports").as_posix(),
        }
    )
    spec = importlib.util.spec_from_file_location("vq360_engine", REPO / "docker" / "net4" / "net4.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["vq360_engine"] = module
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------------------------------- checks
def run(command, **kwargs):
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "MSYS_NO_PATHCONV": "1"},
        **kwargs,
    )


def free_memory_gb() -> float | None:
    if os.name == "nt":
        import ctypes

        class Status(ctypes.Structure):
            _fields_ = [
                ("length", ctypes.c_ulong),
                ("load", ctypes.c_ulong),
                ("total", ctypes.c_ulonglong),
                ("avail", ctypes.c_ulonglong),
                ("tpf", ctypes.c_ulonglong),
                ("apf", ctypes.c_ulonglong),
                ("tv", ctypes.c_ulonglong),
                ("av", ctypes.c_ulonglong),
                ("ae", ctypes.c_ulonglong),
            ]

        status = Status()
        status.length = ctypes.sizeof(Status)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
        return status.avail / 2**30
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) / 2**20
    except OSError:
        pass
    return None


def port_free(port: int) -> bool:
    """A loopback port is free when it can be bound exclusively (also detects a listener whose backlog is full)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
        return True


def port_free_after(port: int, seconds: float = 12.0) -> bool:
    """Right after `stop` the previous proxy can hold a port for a few seconds (seen on Linux/WSL): wait before reporting a conflict."""
    deadline = time.monotonic() + seconds
    while not port_free(port):
        if time.monotonic() >= deadline:
            return False
        time.sleep(1)
    return True


def own_published_ports(prefix: str) -> set[int]:
    """Host ports already published by this deployment's own containers (a restart must not report them as conflicts)."""
    rows = run(["docker", "ps", "--filter", f"name=^{prefix}-", "--format", "{{.Ports}}"]).stdout.splitlines()
    ports: set[int] = set()
    for row in rows:
        for part in row.split(","):
            if "->" in part and ":" in part.split("->")[0]:
                tail = part.split("->")[0].rsplit(":", 1)[1]
                if tail.isdigit():
                    ports.add(int(tail))
    return ports


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def artifact_status(cfg: dict[str, str], folder: Path | None = None, profile: str | None = None) -> list[dict]:
    base = folder or path_of(cfg["VQ360_ARTIFACTS_DIR"])
    profile = profile or cfg["VQ360_PROFILE"]
    rows = []
    for item in json.loads(MANIFEST.read_text(encoding="utf-8"))["artifacts"]:
        if item["kind"] == "ollama_model" or profile not in item["needed_for"]:
            continue
        path = base / item["path"]
        if not path.is_file():
            state = "missing"
        elif path.stat().st_size != item["bytes"]:
            state = "corrupt (size)"
        else:
            state = "ok" if sha256_of(path) == item["sha256"] else "corrupt (sha256)"
        rows.append({"id": item["id"], "path": item["path"], "state": state, "redistribution": item["redistribution"]})
    return rows


def fetch_public(cfg: dict[str, str]) -> None:
    """Download the artifacts that have a public URL (verified by SHA-256; a wrong digest deletes nothing and stops)."""
    base = path_of(cfg["VQ360_ARTIFACTS_DIR"])
    for item in json.loads(MANIFEST.read_text(encoding="utf-8"))["artifacts"]:
        if "url" not in item or cfg["VQ360_PROFILE"] not in item["needed_for"] or (base / item["path"]).is_file():
            continue
        target = base / item["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(target.suffix + ".part")
        print("downloading", item["id"], "from", item["url"])
        with urllib.request.urlopen(item["url"], timeout=60) as response, partial.open("wb") as out:
            shutil.copyfileobj(response, out)
        if sha256_of(partial) != item["sha256"]:
            partial.unlink()
            raise SystemExit(f"ERROR {item['id']}: downloaded file does not match the pinned SHA-256; refused")
        partial.replace(target)


def docker_unreachable_message(executable: str | None = None, detail: str = "") -> str:
    """Actionable text when the Docker daemon does not answer; recognises Docker Desktop's WSL stub (DEP.3B.3)."""
    executable = executable if executable is not None else (shutil.which("docker") or "")
    on_windows_binary = platform.system() == "Linux" and (executable.startswith("/mnt/") or "WSL integration" in detail)
    if on_windows_binary:
        return (
            "The Docker daemon does not answer and `docker` is the Windows Docker Desktop CLI seen from WSL, which does not "
            "forward environment variables: enable Settings > Resources > WSL integration for this distribution in Docker "
            "Desktop (or install Docker Engine in the distribution), then retry"
        )
    return "The Docker daemon does not answer: start Docker Desktop / the docker service, then retry"


def doctor(cfg: dict[str, str], strict: bool = True) -> int:
    profile = PROFILES[cfg["VQ360_PROFILE"]]
    problems, warnings = [], []
    print(
        f"profile={cfg['VQ360_PROFILE']} prefix={cfg['VQ360_PREFIX']} os={platform.system()} python={platform.python_version()}"
    )
    if sys.version_info < (3, 11):  # noqa: UP036 - the launcher itself must run on 3.11
        problems.append("Python 3.11 or newer is required to run this launcher")
    docker = run(["docker", "version", "--format", "{{.Server.Version}}"]) if shutil.which("docker") else None
    if docker is None:
        problems.append("Docker is not installed or not on PATH (install Docker Desktop or Docker Engine)")
    elif docker.returncode:
        problems.append(docker_unreachable_message(detail=docker.stderr or ""))
    else:
        print("docker", docker.stdout.strip())
        compose = run(["docker", "compose", "version", "--short"])
        if compose.returncode:
            problems.append("Docker Compose v2 is missing (`docker compose version` fails)")
        else:
            print("compose", compose.stdout.strip())
    if shutil.which("git") is None:
        warnings.append("git not found (only needed to update the repository)")
    free = free_memory_gb()
    if free is not None:
        print(f"free memory {free:.1f} GB (needs {profile['ram_gb']:.0f} GB for this profile)")
        if free < profile["ram_gb"]:
            (problems if strict else warnings).append(
                f"only {free:.1f} GB of memory available, {profile['ram_gb']:.0f} GB recommended"
            )
    disk = shutil.disk_usage(REPO).free / 2**30
    print(f"free disk {disk:.0f} GB (needs {profile['disk_gb']:.0f} GB)")
    if disk < profile["disk_gb"]:
        problems.append(
            f"only {disk:.0f} GB of disk space available, {profile['disk_gb']:.0f} GB needed for the images"
        )
    own = own_published_ports(cfg["VQ360_PREFIX"]) if docker is not None and not docker.returncode else set()
    invalid = [name for name in profile["ports"] if not cfg[f"VQ360_PORT_{name}"].isdigit() or not 0 < int(cfg[f"VQ360_PORT_{name}"]) < 65536]
    for name in invalid:
        problems.append(f"VQ360_PORT_{name}={cfg[f'VQ360_PORT_{name}']!r} is not a port number (1-65535): fix it in .env")
    busy = [
        (name, int(cfg[f"VQ360_PORT_{name}"]))
        for name in profile["ports"]
        if name not in invalid and int(cfg[f"VQ360_PORT_{name}"]) not in own and not port_free_after(int(cfg[f"VQ360_PORT_{name}"]))
    ]
    for name, port in busy:
        problems.append(f"port {port} (VQ360_PORT_{name}) is already in use: change it in .env")
    states = {row["id"]: row["state"] for row in artifact_status(cfg)}
    bad = {k: v for k, v in states.items() if v != "ok"}
    for key, value in bad.items():
        (problems if value.startswith("corrupt") else warnings).append(f"artifact {key}: {value}")
    print("artifacts:", ", ".join(f"{k}={v}" for k, v in states.items()))
    for line in warnings:
        print("WARNING", line)
    for line in problems:
        print("ERROR", line)
    return 1 if problems else 0


# ---------------------------------------------------------------------------------------------------- actions
def protect(path: Path) -> None:
    """Restrict the generated state (secrets, TLS keys) to the current user."""
    if os.name == "nt":
        user = os.environ.get("USERNAME", "")
        if user:
            run(["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:(OI)(CI)F", "SYSTEM:(OI)(CI)F"])
    else:
        path.chmod(0o700)


def seed_target_state(mount: str, image: str) -> str:
    """`empty`, `partial` (an earlier extraction was interrupted) or `initialised` for a volume name or a host folder."""

    def probe(script: str) -> bool:
        command = ["docker", "run", "--rm", "-v", f"{mount}:/t", "--entrypoint", "sh", image, "-c", script]
        return run(command).returncode == 0

    if probe('test -z "$(ls -A /t)"'):
        return "empty"
    return "partial" if probe("test -e /t/.vq360-seed-incomplete") else "initialised"


def seed_extract(mount: str, image: str, archive: Path) -> subprocess.CompletedProcess:
    """Extract a seed archive into `mount`, leaving the marker `.vq360-seed-incomplete` until tar has succeeded."""
    script = f"touch /t/.vq360-seed-incomplete && tar xzf /a/{archive.name} -C /t && rm /t/.vq360-seed-incomplete"
    command = ["docker", "run", "--rm", "-u", "0", "-v", f"{mount}:/t", "-v", f"{archive.parent.as_posix()}:/a:ro"]
    return run([*command, "--entrypoint", "sh", image, "-c", script])


def import_ms04_seed(net, cfg: dict[str, str]) -> bool:
    base = path_of(cfg["VQ360_ARTIFACTS_DIR"])
    items = [i for i in json.loads(MANIFEST.read_text(encoding="utf-8"))["artifacts"] if i["kind"] == "volume_archive"]
    rows = {r["id"]: r["state"] for r in artifact_status(cfg)}
    if any(rows.get(i["id"]) != "ok" for i in items):
        return False
    image = f"vq360-ms07:{net.TAG}"
    for item in items:
        volume = f"{net.SEED_TARGET}_{item['volume']}"
        run(["docker", "volume", "create", volume])
        state = seed_target_state(volume, image)
        if state == "partial":
            print(f"ERROR volume {volume} holds an interrupted seed import (e.g. out of memory).")
            print(
                "It is not deleted by this tool: use another VQ360_PREFIX, or remove that volume yourself, then retry."
            )
            return False
        if state == "initialised":
            print(volume, "already initialised (kept)")
            continue
        archive = (base / item["path"]).resolve()
        result = seed_extract(volume, image, archive)
        print(volume, "initialised from", item["path"] if result.returncode == 0 else result.stderr[-200:])
        if result.returncode:
            return False
    return True


def observability_compose(cfg: dict[str, str], state: Path, *arguments: str):
    """Optional Prometheus/Grafana profile (observability/compose.yaml) of this deployment; volumes are never removed."""
    folder = REPO / "observability"
    secret = state / "secrets" / "grafana-admin"
    if not secret.exists():
        secret.write_text(secrets.token_urlsafe(32), encoding="ascii", newline="")
    environment = {
        **os.environ,
        "MSYS_NO_PATHCONV": "1",
        "VQ360_OBS_PROJECT": f"{cfg['VQ360_PREFIX']}-obs",
        "VQ360_METRICS_TOKEN_FILE": (state / "secrets" / "metrics-token").as_posix(),
        "VQ360_GRAFANA_SECRET_FILE": secret.as_posix(),
        "VQ360_SERVICES_NETWORK": f"{cfg['VQ360_PREFIX']}-services",
        "VQ360_GRAFANA_PORT": cfg.get("VQ360_PORT_GRAFANA", "3300"),
    }
    return subprocess.run(
        ["docker", "compose", "-f", str(folder / "compose.yaml"), *arguments],
        cwd=folder,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def start(args) -> int:
    cfg = config(args.profile)
    if args.with_observability:
        os.environ["VQ360_OBSERVABILITY"] = "1"  # net4 gives every API the scrape token (read by patched() below)
    code = doctor(cfg, strict=not args.force)
    if code:
        print("Fix the errors above (or use --force for resource warnings), then run again.")
        return code
    profile = PROFILES[cfg["VQ360_PROFILE"]]
    fetch_public(cfg)
    rows = {r["id"]: r["state"] for r in artifact_status(cfg)}
    inference = all(state == "ok" for state in rows.values())
    if not inference and not args.allow_missing_artifacts:
        print("Real inference needs the artifacts of artifacts/manifest.json (not distributed by the repository).")
        print(
            "Provide them (`python deploy/vq360.py artifacts import <folder>`) or start the platform only with --allow-missing-artifacts."
        )
        return 2
    net = engine(cfg)
    state = path_of(cfg["VQ360_STATE_DIR"])
    state.mkdir(parents=True, exist_ok=True)
    protect(state.parent)
    for folder in ("datasets", "reports"):
        (path_of(cfg["VQ360_ARTIFACTS_DIR"]) / folder).mkdir(
            parents=True, exist_ok=True
        )  # optional inputs: empty means no data
    if not args.no_build:
        print("building images from tracked files (first run takes several minutes)")
        if net.build(profile["builds"]):
            print("ERROR image build failed (see the message above)")
            return 3
    made = run(["docker", "network", "create", "--subnet", net.SHARED_SUBNET, net.SERVICES_NET])
    if made.returncode != 0 and run(["docker", "network", "inspect", net.SERVICES_NET]).returncode != 0:
        print(f"ERROR network {net.SERVICES_NET} could not be created: {made.stderr.strip()[:300]}")
        print("Another Docker network probably uses the same addresses: set VQ360_SUBNET_BASE (e.g. 10.252.52) in .env")
        return 4
    if net.init():
        return 4
    protect(state)
    projects = [p for p in profile["projects"] if inference or p not in NEEDS_MODELS]
    if args.with_assistant and "ms06" not in projects:
        projects.insert(-2, "ms06")  # before the portal and the gateway
    if inference and not import_ms04_seed(net, cfg):
        print("ERROR the MS04 registry could not be initialised from the artifacts")
        return 5
    mod = net.patched()
    original = mod.projects

    def projects_with_profile():
        specs = original()
        if cfg["VQ360_PROFILE"] == "demo" and "portal" in specs:
            specs["portal"]["up"] = ["frontend"]
        return specs

    mod.projects = projects_with_profile
    print("starting", ", ".join(projects))
    up = mod.up(["ms07"], wait=True)
    if up["ms07"]["returncode"] or up["ms07"].get("not_ready"):
        print("ERROR MS07 (authentication) is not ready:", up["ms07"])
        return 6
    marker = state / ".accounts-done"
    if not marker.exists():
        net.provision_accounts()
        marker.write_text("done", encoding="ascii")
    report = {}
    for project in projects[1:]:
        if project == "ms06" and cfg["VQ360_ASSISTANT"] == "off":
            continue
        result = mod.up([project], wait=True)
        report[project] = (
            "ready"
            if result[project]["returncode"] == 0 and not result[project].get("not_ready")
            else f"NOT READY {result[project].get('not_ready') or result[project]['tail']}"
        )
    print("services:", json.dumps(report, indent=1))
    print(
        f"portal: https://127.0.0.1:{cfg['VQ360_PORT_PORTAL']}/   (trust the local CA: {(state / 'tls/ca/ca.pem').as_posix()})"
    )
    print(
        f"accounts: vq-admin, vq-operator, ... passwords are in {(state / 'secrets').as_posix()}/vq-<role>-password (never printed; change them from the Administration page)"
    )
    if not inference:
        print(
            "NOTE inference artifacts are missing: MS02, the registry and MLflow are not started; anomaly detection is unavailable."
        )
    critical = {k: v for k, v in report.items() if k != "ms06"}  # the assistant is optional (needs Ollama)
    code = 0 if all(v == "ready" for v in critical.values()) else 7
    if args.with_observability:
        result = observability_compose(cfg, state, "up", "-d")
        if result.returncode:
            print("WARNING the observability profile did not start:", (result.stderr or result.stdout).strip()[-300:])
            print("(if Docker reports exhausted address pools, see observability/compose.subnet.yaml); the platform itself is up")
        else:
            print(f"observability: Grafana http://127.0.0.1:{cfg.get('VQ360_PORT_GRAFANA', '3300')}/ (user admin, password in {(state / 'secrets/grafana-admin').as_posix()})")
    return code


def stop(args) -> int:
    cfg = config()
    info = run(["docker", "info"])
    if info.returncode != 0:
        print("ERROR nothing was stopped.", docker_unreachable_message(detail=info.stderr or ""))
        return 1
    net = engine(cfg)
    mod = net.patched()
    obs = observability_compose(cfg, path_of(cfg["VQ360_STATE_DIR"]), "down")  # no-op when the profile was never started
    if obs.returncode:
        print("WARNING the observability profile could not be stopped:", (obs.stderr or obs.stdout).strip()[-200:])
    result = mod.down()
    codes = {k: v["returncode"] for k, v in result.items()}
    print(json.dumps(codes))
    if any(codes.values()):
        print(
            "ERROR some projects could not be stopped (see the codes above); volumes, secrets and artifacts are untouched"
        )
        return 1
    print("containers stopped; volumes, secrets and artifacts are kept")
    return 0


def status(args) -> int:
    cfg = config()
    prefix = cfg["VQ360_PREFIX"]
    rows = run(
        ["docker", "ps", "-a", "--filter", f"name={prefix}-", "--format", "{{.Names}}|{{.Status}}|{{.Image}}"]
    ).stdout.splitlines()
    for row in rows:
        print(row.replace("|", "   "))
    if not rows:
        print("no container of this deployment")
    print(f"portal: https://127.0.0.1:{cfg['VQ360_PORT_PORTAL']}/")
    if any("-obs-" in row for row in rows):
        print(f"observability: Grafana http://127.0.0.1:{cfg['VQ360_PORT_GRAFANA']}/")
    return 0


def artifacts_command(args) -> int:
    cfg = config()
    base = path_of(cfg["VQ360_ARTIFACTS_DIR"])
    if args.action == "import":
        source = Path(args.folder).resolve()
        rows = artifact_status(cfg, source)
        bad = [r for r in rows if r["state"].startswith("corrupt")]
        if bad:
            print("REFUSED: corrupted artifacts:", [r["id"] for r in bad])
            return 1
        for item in json.loads(MANIFEST.read_text(encoding="utf-8"))["artifacts"]:
            if item["kind"] != "ollama_model" and (source / item["path"]).is_file():
                target = base / item["path"]
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source / item["path"], target)
    rows = artifact_status(cfg)
    for row in rows:
        print(f"{row['state']:<16} {row['path']}  [{row['redistribution']}]")
    return 0 if all(r["state"] == "ok" for r in rows) else 1


def ollama_command(args) -> int:
    item = next(i for i in json.loads(MANIFEST.read_text(encoding="utf-8"))["artifacts"] if i["kind"] == "ollama_model")
    if shutil.which("ollama") is None:
        print("Ollama is not installed (https://ollama.com). The assistant (MS06) stays optional.")
        return 1

    def digest() -> str | None:
        try:
            with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=5) as response:
                models = json.load(response)["models"]
            return next((m["digest"] for m in models if m["name"] == item["model"]), None)
        except OSError:
            return None

    if digest() is None:
        print("pulling", item["model"], "(about 1.9 GB)")
        if subprocess.run(["ollama", "pull", item["model"]]).returncode:
            return 1
    found = digest()
    print("digest", found)
    if found != item["digest"]:
        print("ERROR the model digest differs from the pinned one:", item["digest"])
        return 1
    print("assistant model verified")
    return 0


def verify(args) -> int:
    """Run the demo smoke journeys (deploy/verify_demo.py) through the gateway, with this deployment's settings."""
    cfg = config()
    # Journey scripts read the frozen manifest under /ev/ms02-l09/models: provide it from the verified artifact.
    evidence = path_of(cfg["VQ360_STATE_DIR"]).parent / "evidence"
    frozen = path_of(cfg["VQ360_ARTIFACTS_DIR"]) / "models" / "frozen-l08.json"
    if frozen.is_file() and "VQ360_EVIDENCE_DIR" not in os.environ:
        (evidence / "ms02-l09" / "models").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(frozen, evidence / "ms02-l09" / "models" / "frozen-l08.json")
        os.environ["VQ360_EVIDENCE_DIR"] = evidence.as_posix()
    net = engine(cfg)
    script = Path(args.script) if args.script else REPO / "deploy" / "verify_demo.py"
    return net.run_in_gateway(script if script.is_absolute() else REPO / script, list(args.arguments))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    doctor_p = sub.add_parser("doctor")
    doctor_p.add_argument("--profile", choices=sorted(PROFILES))
    start_p = sub.add_parser("start")
    start_p.add_argument("--profile", choices=sorted(PROFILES))
    start_p.add_argument("--allow-missing-artifacts", action="store_true")
    start_p.add_argument("--no-build", action="store_true")
    start_p.add_argument("--with-assistant", action="store_true")
    start_p.add_argument(
        "--with-observability", action="store_true", help="also start Prometheus, Alertmanager and Grafana (optional)"
    )
    start_p.add_argument("--force", action="store_true", help="continue despite resource warnings (not despite errors)")
    sub.add_parser("stop")
    sub.add_parser("status")
    verify_p = sub.add_parser("verify")
    verify_p.add_argument("script", nargs="?", help="journey script run in the gateway namespace (default: demo)")
    verify_p.add_argument("arguments", nargs="*")
    art = sub.add_parser("artifacts")
    art.add_argument("action", choices=["verify", "import"])
    art.add_argument("folder", nargs="?")
    sub.add_parser("ollama")
    args = parser.parse_args()
    started = time.time()
    code = {
        "doctor": lambda a: doctor(config(a.profile)),
        "start": start,
        "stop": stop,
        "status": status,
        "verify": verify,
        "artifacts": artifacts_command,
        "ollama": ollama_command,
    }[args.command](args)
    if args.command in {"start", "stop"}:
        print(f"done in {time.time() - started:.0f} s (exit {code})")
    return code


if __name__ == "__main__":
    sys.exit(main())
