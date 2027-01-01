# ruff: noqa: E501
"""Verified backup of the main VisionQuality AI 360 stack before a migration (nothing is deleted or modified).

  python docker/migration/backup_main.py [--dry-run] [--restart] <new-backup-dir>

1. PostgreSQL (MS07, MS03): logical `pg_dump -Fc` taken while the databases run (consistent snapshot).
2. The application containers are stopped gracefully (SIGTERM, containers kept) so SQLite/WAL files are checkpointed
   and every volume can be archived cold. Containers are NOT removed; volumes are mounted read-only.
3. Each of the 11 volumes -> `<volume>.tgz`, then SHA-256 of every archive.
4. Restore tests into throw-away tmpfs/anonymous storage (never over an original volume): tar readable, SQLite
   `PRAGMA integrity_check`, PostgreSQL dumps restored into a temporary postgres, MS04 artifact digests re-computed.
5. State directory (secrets, TLS), `docker inspect` of every main container, immutable image tags `pre-<backup folder name>`
   (never moved: an existing tag is kept), Git bundle.
The backup directory is restricted to the current Windows user. Secret values are never printed.

DEP.3A: `--help` has no effect; the target is validated before anything is touched (new folder outside the Git
worktree, Docker reachable, volumes, database containers and helper image present); `--dry-run` stops there; if the
backup fails after the containers were stopped they are brought back with `l15c_stack.py up`; `--restart` does the
same after a successful backup. Without `--restart` a successful backup leaves the stack stopped for the migration.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STATE = REPO / "services/visionquality-frontend/deploy/.state/vq360-l15b-verify"
HELPER = "vq360-ms07:l15b"  # an existing local image with tar, python and sqlite3 (never modified)
VOLUMES = [
    "vq360-l15b-verify-ms07_database_data",
    "vq360-l15b-verify-ms06_history",
    "vq360-l15b-verify-portal_studio",
    "vq360-l15c-bundle-ms04_tracking",
    "vq360-l15c-bundle-ms04_artifacts",
    "vq360-l15c-bundle-ms04_governance",
    "vq360-l15c-ms01_inspections",
    "vq360-l15c-ms03_catalogue",
    "vq360-l15c-ms03_objects",
    "vq360-l15c-ms05_prefect",
    "vq360-l15c-ms05_quality",
]
PG = {"ms07": ("vq360-l15b-verify-ms07-db-1", "ms07"), "ms03": ("vq360-l15c-ms03-db-1", "ms03")}
REPORT: dict = {"steps": []}


def run(command, **kwargs):
    return subprocess.run(command, env={**os.environ, "MSYS_NO_PATHCONV": "1"}, **kwargs)


def note(name, **data):
    REPORT["steps"].append({"step": name, **data})
    print(name, json.dumps(data)[:240], flush=True)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def backup(target: Path, state: dict) -> int:
    target.mkdir(parents=True, exist_ok=False)
    me = os.environ.get("USERNAME", "")
    if os.name == "nt" and me:  # restrict the backup to the current user (it contains secrets)
        run(
            ["icacls", str(target), "/inheritance:r", "/grant:r", f"{me}:(OI)(CI)F", "SYSTEM:(OI)(CI)F"],
            capture_output=True,
        )
    (target / "volumes").mkdir()
    (target / "postgres").mkdir()
    # 1) logical PostgreSQL dumps while the databases run
    for name, (container, database) in PG.items():
        out = target / "postgres" / f"{name}.dump"
        with out.open("wb") as handle:
            result = run(
                ["docker", "exec", container, "pg_dump", "-U", "postgres", "-Fc", database],
                stdout=handle,
                stderr=subprocess.PIPE,
            )
        note("pg_dump", db=name, rc=result.returncode, bytes=out.stat().st_size)
        if result.returncode or out.stat().st_size < 1000:
            print(result.stderr.decode()[-300:])
            return 1
    # 2) graceful stop (containers kept) of every main-stack container
    names = run(["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True).stdout.split()
    main_names = [n for n in names if n.startswith(("vq360-l15b-verify-", "vq360-l15c-"))]
    (target / "running-containers-before.txt").write_text("\n".join(main_names), encoding="utf-8")
    state["stopped"] = main_names
    run(["docker", "stop", "-t", "30", *main_names], capture_output=True)
    note("stopped", containers=len(main_names))
    # 3) volume archives, read-only
    for volume in VOLUMES:
        archive = f"{volume}.tgz"
        result = run(
            [
                "docker",
                "run",
                "--rm",
                "-u",
                "0",
                "-v",
                f"{volume}:/v:ro",
                "-v",
                f"{(target / 'volumes').as_posix()}:/b",
                "--entrypoint",
                "tar",
                HELPER,
                "czf",
                f"/b/{archive}",
                "-C",
                "/v",
                ".",
            ],
            capture_output=True,
            text=True,
        )
        path = target / "volumes" / archive
        note("archive", volume=volume, rc=result.returncode, bytes=path.stat().st_size if path.exists() else None)
        if (
            result.returncode not in (0, 1) or not path.exists()
        ):  # tar exit 1 = file changed while reading (not expected cold)
            print(result.stderr[-300:])
            return 1
    # 4) SHA-256 manifest
    lines = []
    for path in sorted((target / "volumes").glob("*.tgz")) + sorted((target / "postgres").glob("*.dump")):
        lines.append(f"{sha256(path)}  {path.relative_to(target).as_posix()}")
    (target / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="ascii")
    note("sha256", files=len(lines))
    # 5) state, configuration, image tags, git
    state_copy = target / "state"
    run(["robocopy", str(STATE), str(state_copy), "/E", "/NFL", "/NDL", "/NJH", "/NJS", "/NP"], capture_output=True)
    note("state_copied", files=sum(1 for _ in state_copy.rglob("*") if _.is_file()))
    inspect = run(
        [
            "docker",
            "inspect",
            *[
                n
                for n in run(
                    ["docker", "ps", "-a", "--format", "{{.Names}}"], capture_output=True, text=True
                ).stdout.split()
                if n.startswith(("vq360-l15b-verify-", "vq360-l15c-"))
            ],
        ],
        capture_output=True,
        text=True,
    )
    (target / "containers-inspect.json").write_text(inspect.stdout, encoding="utf-8")
    images = sorted(
        {
            line.split("|")[1]
            for line in run(
                ["docker", "ps", "-a", "--format", "{{.Names}}|{{.Image}}"], capture_output=True, text=True
            ).stdout.splitlines()
            if line.startswith(("vq360-l15b-verify-", "vq360-l15c-"))
            and line.split("|")[1].startswith(("vq360", "visionquality360"))
        }
    )
    # Immutable rollback tags (L16.2): named after this backup and never moved. An existing tag is left alone, so a
    # second backup can no longer repoint an earlier rollback tag (the former fixed ":pre-net5" was overwritten).
    suffix = "pre-" + "".join(c if c.isalnum() or c in "._-" else "-" for c in target.name.lower())
    tagged, kept = [], []
    for image in images:
        repository = image.rsplit(":", 1)[0]
        wanted = f"{repository}:{suffix}"
        if run(["docker", "image", "inspect", wanted], capture_output=True).returncode == 0:
            kept.append(wanted)
            continue
        run(["docker", "tag", image, wanted], capture_output=True)
        tagged.append(wanted)
    note("image_tags", images=images, tagged=tagged, kept_existing=kept)
    run(["git", "bundle", "create", str(target / "repo-all-refs.bundle"), "--all"], cwd=REPO, capture_output=True)
    (target / "HEAD.txt").write_text(
        run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout, encoding="ascii"
    )
    # 6) restore tests, never over an original volume
    verify = run(
        [sys.executable, str(Path(__file__).with_name("verify_backup.py")), str(target)], capture_output=True, text=True
    )
    print(verify.stdout)
    REPORT["verification_rc"] = verify.returncode
    (target / "backup-report.json").write_text(json.dumps(REPORT, indent=1), encoding="utf-8")
    return verify.returncode


NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{2,79}")


def preflight(target: Path) -> list[str]:
    """Return every reason why a backup must not start (nothing is created, stopped or modified)."""
    problems = []
    resolved = target.resolve()
    if not NAME.fullmatch(target.name):
        problems.append("the folder name must be 3-80 characters of letters, digits, '.', '_' or '-' (it names the rollback tags)")
    if resolved == REPO or REPO in resolved.parents:
        problems.append("the backup holds database dumps and secrets: choose a folder outside the Git worktree")
    if resolved.exists():
        problems.append("the target already exists: backups are never overwritten")
    elif not resolved.parent.is_dir():
        problems.append("the parent folder of the target does not exist")
    if run(["docker", "info"], capture_output=True).returncode:
        problems.append("Docker is not reachable")
        return problems
    missing = [v for v in VOLUMES if run(["docker", "volume", "inspect", v], capture_output=True).returncode]
    if missing:
        problems.append(f"missing volumes: {', '.join(missing)}")
    for name, (container, _) in PG.items():
        running = run(["docker", "inspect", "-f", "{{.State.Running}}", container], capture_output=True, text=True)
        if running.returncode or running.stdout.strip() != "true":
            problems.append(f"the {name} database container {container} is not running")
    if run(["docker", "image", "inspect", HELPER], capture_output=True).returncode:
        problems.append(f"the helper image {HELPER} is missing")
    return problems


def recover(names: list[str]) -> int:
    """Bring the stopped main stack back with the documented command (volumes and containers are untouched)."""
    print("recovering the main stack:", len(names), "containers were stopped", flush=True)
    result = run([sys.executable, str(REPO / "services/visionquality-frontend/deploy/l15c_stack.py"), "up"], capture_output=True)
    print("recovery rc=", result.returncode, flush=True)
    return result.returncode


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="backup_main.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("target", type=Path, help="new backup folder, outside the Git worktree")
    parser.add_argument("--dry-run", action="store_true", help="validate and print the plan; change nothing")
    parser.add_argument("--restart", action="store_true", help="bring the stack back after a successful backup")
    arguments = parser.parse_args(argv)
    problems = preflight(arguments.target)
    if problems:
        print("backup refused, nothing was touched:", *problems, sep="\n - ")
        return 2
    if arguments.dry_run:
        names = run(["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True).stdout.split()
        main_names = [n for n in names if n.startswith(("vq360-l15b-verify-", "vq360-l15c-"))]
        print(f"dry run ok: would dump {', '.join(PG)}, stop {len(main_names)} containers, archive {len(VOLUMES)} volumes")
        return 0
    state: dict = {"stopped": []}
    try:
        code = backup(arguments.target, state)
    except BaseException:
        if state["stopped"]:
            recover(state["stopped"])
        raise
    if state["stopped"] and (code != 0 or arguments.restart):
        code = recover(state["stopped"]) or code
    return code


if __name__ == "__main__":
    started = time.time()
    code = main(sys.argv[1:])
    print("backup finished rc=", code, "in", round(time.time() - started), "s")
    sys.exit(code)
