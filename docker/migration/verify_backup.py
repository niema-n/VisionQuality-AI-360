# ruff: noqa: E501
"""Verify a backup made by backup_main.py: digests, readable archives, SQLite integrity, PostgreSQL restorability.

Restores only into throw-away storage (docker --tmpfs, anonymous containers). Original volumes are never written.
"""

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
HELPER = "vq360-ms07:l15b"
PG_IMAGE = "postgres:17-bookworm"
MANIFEST = REPO / "evidence/ms00-l15/isolated-bundle/ms04-volume-manifest.json"
RESULT: dict = {}
SQLITE_SCRIPT = r"""
import os, sqlite3, sys, json
found = {}
for root, _, files in os.walk('/r'):
    for name in files:
        path = os.path.join(root, name)
        try:
            with open(path, 'rb') as f:
                head = f.read(16)
        except OSError:
            continue
        if head.startswith(b'SQLite format 3'):
            con = sqlite3.connect('file:' + path + '?mode=ro', uri=True)
            found[os.path.relpath(path, '/r')] = con.execute('PRAGMA integrity_check').fetchone()[0]
            con.close()
print(json.dumps(found))
"""

DIGEST_SCRIPT = r"""
import hashlib, os
for root, _, files in os.walk("/r"):
    for n in files:
        p = os.path.join(root, n)
        print(os.path.relpath(p, "/r").replace(os.sep, "/"), hashlib.sha256(open(p, "rb").read()).hexdigest())
"""


def run(command, **kwargs):
    return subprocess.run(
        command, env={**os.environ, "MSYS_NO_PATHCONV": "1"}, capture_output=True, text=True, **kwargs
    )


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def main(target: Path) -> int:
    ok = True
    tools = target / "tools"
    tools.mkdir(exist_ok=True)
    (tools / "sqlite_check.py").write_text(SQLITE_SCRIPT, encoding="utf-8")
    (tools / "digests.py").write_text(DIGEST_SCRIPT, encoding="utf-8")
    # digests
    bad = [
        line
        for line in (target / "SHA256SUMS.txt").read_text(encoding="ascii").splitlines()
        if digest(target / line.split("  ", 1)[1]) != line.split("  ", 1)[0]
    ]
    RESULT["sha256_mismatches"] = bad
    ok &= not bad
    # archives readable + SQLite integrity inside a tmpfs restore
    sqlite_report, archives = {}, {}
    for archive in sorted((target / "volumes").glob("*.tgz")):
        size = "1200m" if "artifacts" in archive.name else "400m"
        result = run(
            [
                "docker",
                "run",
                "--rm",
                "-u",
                "0",
                "--tmpfs",
                f"/r:size={size}",
                "-v",
                f"{(target / 'volumes').as_posix()}:/b:ro",
                "-v",
                f"{tools.as_posix()}:/t:ro",
                "--entrypoint",
                "sh",
                HELPER,
                "-c",
                f"tar xzf /b/{archive.name} -C /r && echo files=$(find /r -type f | wc -l) && python /t/sqlite_check.py",
            ]
        )
        lines = result.stdout.strip().splitlines()
        archives[archive.name] = {
            "rc": result.returncode,
            "files": lines[0] if lines else "",
            "stderr": result.stderr[-120:],
        }
        if result.returncode == 0 and len(lines) > 1:
            found = json.loads(lines[-1])
            if found:
                sqlite_report[archive.name] = found
        ok &= result.returncode == 0
    RESULT["archives"] = archives
    RESULT["sqlite_integrity"] = sqlite_report
    ok &= all(value == "ok" for found in sqlite_report.values() for value in found.values())
    # PostgreSQL dumps restored into a temporary server
    pg = {}
    for dump in sorted((target / "postgres").glob("*.dump")):
        name = f"vq360-backup-verify-{dump.stem}"
        run(["docker", "rm", "-f", name])
        run(
            [
                "docker",
                "run",
                "-d",
                "--rm",
                "--name",
                name,
                "--tmpfs",
                "/var/lib/postgresql/data",
                "-e",
                "POSTGRES_PASSWORD=throwaway",
                "-e",
                "POSTGRES_HOST_AUTH_METHOD=trust",
                "-v",
                f"{(target / 'postgres').as_posix()}:/b:ro",
                PG_IMAGE,
            ]
        )
        for _ in range(40):
            if run(["docker", "exec", name, "pg_isready", "-U", "postgres"]).returncode == 0:
                break
            time.sleep(1.5)
        restore = run(
            [
                "docker",
                "exec",
                name,
                "sh",
                "-c",
                f"createdb -U postgres check && pg_restore -U postgres --no-owner --no-privileges -d check /b/{dump.name} && psql -U postgres -d check -Atc \"select count(*) from information_schema.tables where table_schema='public'\"",
            ]
        )
        run(
            [
                "docker",
                "exec",
                name,
                "psql",
                "-U",
                "postgres",
                "-d",
                "check",
                "-Atc",
                "select sum(n_live_tup)::int from pg_stat_user_tables",
            ]
        )
        pg[dump.stem] = {
            "restore_rc": restore.returncode,
            "public_tables": restore.stdout.strip().splitlines()[-1:] if restore.stdout else "",
            "stderr": restore.stderr[-160:],
        }
        run(["docker", "stop", name])
        ok &= restore.returncode == 0
    RESULT["postgres_restore"] = pg
    # MS04 artifact digests against the L15 bundle manifest (files may have been added since; none may differ)
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))["artifact_files"]
    check = run(
        [
            "docker",
            "run",
            "--rm",
            "-u",
            "0",
            "--tmpfs",
            "/r:size=1200m",
            "-v",
            f"{(target / 'volumes').as_posix()}:/b:ro",
            "-v",
            f"{tools.as_posix()}:/t:ro",
            "--entrypoint",
            "sh",
            HELPER,
            "-c",
            "tar xzf /b/vq360-l15c-bundle-ms04_artifacts.tgz -C /r && python /t/digests.py",
        ]
    )
    actual = dict(line.rsplit(" ", 1) for line in check.stdout.splitlines() if " " in line)
    missing = [m["path"] for m in manifest if m["path"] not in actual]
    different = [m["path"] for m in manifest if m["path"] in actual and actual[m["path"]] != m["sha256"]]
    RESULT["ms04_artifacts"] = {
        "manifest_files": len(manifest),
        "files_in_backup": len(actual),
        "missing": missing[:5],
        "different": different[:5],
    }
    ok &= not missing and not different
    RESULT["ok"] = bool(ok)
    (target / "verification.json").write_text(json.dumps(RESULT, indent=1), encoding="utf-8")
    print(json.dumps(RESULT, indent=1)[:3500])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
