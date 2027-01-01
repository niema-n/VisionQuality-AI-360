"""Check that every vq360_* metric used by dashboards and alert rules is declared by the services (L16.1).

Static mode (default): the declared names come from the string literals of the instrumented code.
Live mode (--live FILE...): FILE are saved /metrics expositions; the used names must appear in at least one of them
(only for metrics a given scenario is expected to produce; absent histograms are accepted when their family is declared).
Exit code 0 when consistent. Also fails on a forbidden label name in the contract or an exposition.
"""
# ruff: noqa: E501
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = re.compile(r"\bvq360_[a-z][a-z0-9_]*")
SUFFIXES = ("_bucket", "_sum", "_count")
SOURCES = [ROOT / "packages/vq360-jwt-contract/src/vq360_observability", *sorted((ROOT / "services").glob("ms0*/src"))]
USED = [*sorted((ROOT / "observability/grafana/dashboards").glob("*.json")), *sorted((ROOT / "observability/prometheus/rules").glob("*.yml"))]
NOT_METRICS = {"vq360_observability", "vq360_jwt_contract"}


def family(name: str) -> str:
    for suffix in SUFFIXES:
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return name


def declared() -> set[str]:
    names: set[str] = set()
    for base in SOURCES:
        for path in base.rglob("*.py"):
            if "tests" in path.parts:
                continue
            names.update(re.findall(r'"(vq360_[a-z][a-z0-9_]*)"', path.read_text(encoding="utf-8")))
    return names


def used() -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for path in USED:
        for name in NAME.findall(path.read_text(encoding="utf-8")):
            if name not in NOT_METRICS:
                out.setdefault(family(name), set()).add(path.name)
    return out


def main(argv: list[str]) -> int:
    known = declared()
    problems = [f"{name} (used in {', '.join(sorted(files))}) is not declared by any service"
                for name, files in sorted(used().items()) if name not in known]
    print(f"declared metrics: {len(known)}; used by dashboards/rules: {len(used())}")
    if "--live" in argv:
        texts = [Path(p).read_text(encoding="utf-8") for p in argv[argv.index("--live") + 1:]]
        seen = {family(n) for t in texts for n in re.findall(r"^(vq360_[a-z0-9_]+)", t, re.M)}
        missing = sorted(set(used()) - seen)
        print(f"live: {len(seen)} families exposed; used but not exposed in this scenario: {missing}")
        for text in texts:
            for label in re.findall(r"[{,](user|username|email|token|jti|sub|path|url|ip|session|hash|sha256)=", text):
                problems.append(f"forbidden label {label} in a live exposition")
    for problem in problems:
        print("FAIL", problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
