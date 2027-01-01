"""SHA-256 fingerprints of the frozen artefacts, to prove that a test run left them untouched.

  frozen_fingerprints.py --out before.json
  frozen_fingerprints.py --compare before.json     exit 1 if any file was added, removed or changed
Roots: the frozen MS02 PatchCore models, the MS04 backbone weights, the frozen MS03 Gold releases. Read-only,
standard library only. Paths in the report are relative to the repository root; no content is printed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
ROOTS = ["evidence/ms02-l09/models", "evidence/ms04-l07/weights", "evidence/ms03-l04/gold", "evidence/ms03-l06/gold"]


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fingerprints() -> dict:
    files = {}
    for root in ROOTS:
        for path in sorted((REPO / root).rglob("*")):
            if path.is_file():
                files[path.relative_to(REPO).as_posix()] = {"sha256": digest(path), "bytes": path.stat().st_size}
    tree = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    return {"roots": ROOTS, "files": files, "tree_sha256": tree}


def compare(before: dict, now: dict) -> dict:
    a, b = before["files"], now["files"]
    return {
        "added": sorted(set(b) - set(a)),
        "removed": sorted(set(a) - set(b)),
        "changed": sorted(k for k in set(a) & set(b) if a[k]["sha256"] != b[k]["sha256"]),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path)
    group.add_argument("--compare", type=Path)
    args = parser.parse_args()
    now = fingerprints()
    if args.out:
        args.out.write_text(json.dumps(now, indent=1), encoding="utf-8")
        print(f"{len(now['files'])} files, tree {now['tree_sha256'][:16]}")
        return 0
    result = compare(json.loads(args.compare.read_text(encoding="utf-8")), now)
    identical = not any(result.values())
    print(json.dumps({"files": len(now["files"]), "identical": identical, **result}))
    return 0 if identical else 1


if __name__ == "__main__":
    sys.exit(main())
