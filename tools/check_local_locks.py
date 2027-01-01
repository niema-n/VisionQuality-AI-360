"""Check that the local tooling locks agree with pyproject.toml (the single source of truth).

  python tools/check_local_locks.py

* every pin of `[dependency-groups]` appears, with the same version, in the matching requirements lock;
* when poetry.lock exists, every package it locks has the same version as the requirements lock (no contradictory
  second source of truth); when it does not exist the script says so (it is generated with `poetry lock`).
Standard library only; Python 3.11+.
"""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GROUPS = {"dev": "requirements-local.lock.txt", "browser": "requirements-browser.lock.txt"}


def pins(text: str) -> dict[str, str]:
    return {
        m.group(1).lower().replace("_", "-"): m.group(2)
        for m in re.finditer(r"^([A-Za-z0-9_.-]+)==([^\s\\;]+)", text, re.M)
    }


def main() -> int:
    problems: list[str] = []
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    locked: dict[str, str] = {}
    for group, filename in GROUPS.items():
        lock = pins((ROOT / filename).read_text(encoding="utf-8"))
        locked.update(lock)
        for requirement in project["dependency-groups"][group]:
            name, _, version = requirement.partition("==")
            if lock.get(name.lower()) != version:
                problems.append(f"{filename}: {name} should be {version}, found {lock.get(name.lower())}")
    poetry = ROOT / "poetry.lock"
    if poetry.exists():
        data = tomllib.loads(poetry.read_text(encoding="utf-8"))
        for package in data.get("package", []):
            name = package["name"].lower().replace("_", "-")
            if name in locked and locked[name] != package["version"]:
                problems.append(
                    f"poetry.lock: {name} {package['version']} differs from the requirements lock {locked[name]}"
                )
        print("poetry.lock compared with the requirements locks")
    else:
        print(
            "poetry.lock is not present: generate it with `poetry lock` on a machine where Poetry can run (see README)"
        )
    for problem in problems:
        print("MISMATCH", problem)
    print("local locks consistent" if not problems else f"{len(problems)} mismatch(es)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
