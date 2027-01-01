"""Shared serialization and integrity helpers for the isolated benchmark."""

import hashlib
import json
from pathlib import Path


def read_json(path: Path):
    return json.loads(path.read_bytes())


def canonical_json(value) -> bytes:
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()


def write_json(path: Path, value) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_bytes(canonical_json(value))
    temporary.replace(path)


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()
