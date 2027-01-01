"""Write a checksum manifest for mounted isolated MS04 restore volumes."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def manifest_tree(root: Path) -> list[dict[str, str | int]]:
    records = []
    for path in sorted(root.rglob("*")):
        if path.is_file():
            records.append(
                {
                    "path": path.relative_to(root).as_posix(),
                    "size": path.stat().st_size,
                    "sha256": digest(path),
                }
            )
    return records


def database_check(path: Path) -> dict[str, str | int]:
    connection = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
    try:
        integrity = connection.execute("PRAGMA quick_check").fetchone()[0]
    finally:
        connection.close()
    return {"quick_check": integrity, "size": path.stat().st_size, "sha256": digest(path)}


def main() -> None:
    artifacts = manifest_tree(Path("/artifacts"))
    databases = {
        "tracking": database_check(Path("/tracking/mlflow.db")),
        "governance": database_check(Path("/governance/registry.db")),
    }
    result = {
        "result": "isolated read-only MS04 restore bundle",
        "artifact_files": artifacts,
        "databases": databases,
    }
    Path("/out/ms04-volume-manifest.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "artifact_files": len(artifacts),
                "artifact_bytes": sum(item["size"] for item in artifacts),
                "database_checks": databases,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
