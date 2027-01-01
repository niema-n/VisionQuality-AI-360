"""Blocking policy on Trivy JSON reports (also runnable locally).

  python tools/ci/trivy_policy.py REPORT.json|FOLDER ... [--exceptions tools/security/trivy_exceptions.json]

Rules (CRITICAL only; HIGH stays a report, listed in the summary):
  1. a CRITICAL that has a fixed version always fails;
  2. a CRITICAL without fix fails unless an individual, unexpired exception names its CVE and its package;
  3. an exception may carry `applies_to`: it then covers only reports or targets whose name contains one of those words;
     an expired exception fails again; an exception must carry a justification, measures, a date and live at most
     `max_days` days; exceptions that match nothing are reported so that they get removed.
Nothing is filtered out of the reports: accepted CRITICALs are still printed.
"""

# ruff: noqa: E501
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

REQUIRED = ("id", "package", "scope", "justification", "compensating_measures", "added", "expires", "review")


@dataclass
class Result:
    violations: list[str] = field(default_factory=list)
    accepted: list[str] = field(default_factory=list)
    unused: list[str] = field(default_factory=list)
    high: int = 0
    critical: int = 0


def load_exceptions(path: Path, today: date) -> tuple[dict[tuple[str, str], dict], list[str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    max_days = int(data.get("max_days", 120))
    by_key: dict[tuple[str, str], dict] = {}
    problems: list[str] = []
    for entry in data.get("exceptions", []):
        missing = [name for name in REQUIRED if not str(entry.get(name, "")).strip()]
        label = f"{entry.get('id', '?')}/{entry.get('package', '?')}"
        if missing:
            problems.append(f"exception {label}: missing {', '.join(missing)}")
            continue
        added, expires = date.fromisoformat(entry["added"]), date.fromisoformat(entry["expires"])
        if (expires - added).days > max_days:
            problems.append(f"exception {label}: lives {(expires - added).days} days (maximum {max_days})")
        if expires < today:
            problems.append(f"exception {label}: expired on {expires} - review it (renew with a new justification or fix the image)")
            continue
        by_key[(entry["id"], entry["package"])] = entry
    return by_key, problems


def covers(entry: dict, file: Path, target: str) -> bool:
    """An exception without `applies_to` covers every report; with it, only the components it names."""
    names = entry.get("applies_to") or []
    return not names or any(name in f"{file.stem} {target}" for name in names)


def reports(paths: list[Path]) -> list[Path]:
    files: list[Path] = []
    for path in paths:
        files.extend(sorted(path.glob("*.json")) if path.is_dir() else [path])
    return files


def evaluate(files: list[Path], exceptions_path: Path, today: date) -> Result:
    result = Result()
    approved, problems = load_exceptions(exceptions_path, today)
    result.violations.extend(problems)
    seen: set[tuple[str, str]] = set()
    for file in files:
        try:
            report = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            result.violations.append(f"{file.name}: unreadable Trivy report ({error.__class__.__name__}) - a scan that did not run never passes")
            continue
        for target in report.get("Results") or []:
            for vuln in target.get("Vulnerabilities") or []:
                severity = vuln.get("Severity")
                if severity == "HIGH":
                    result.high += 1
                if severity != "CRITICAL":
                    continue
                result.critical += 1
                key = (vuln.get("VulnerabilityID", "?"), vuln.get("PkgName", "?"))
                where = f"{file.stem} / {target.get('Target', '?')}: {key[0]} in {key[1]} {vuln.get('InstalledVersion', '')}"
                if vuln.get("FixedVersion"):
                    result.violations.append(f"{where} - fixable (fixed in {vuln['FixedVersion']}): update it")
                elif key in approved and not covers(approved[key], file, target.get("Target", "")):
                    result.violations.append(f"{where} - CRITICAL without fix: the exception does not cover this component ({', '.join(approved[key]['applies_to'])})")
                elif key in approved:
                    seen.add(key)
                    result.accepted.append(f"{where} - accepted until {approved[key]['expires']}")
                else:
                    result.violations.append(f"{where} - CRITICAL without fix and without approved exception")
    for key in approved:
        if key not in seen:
            result.unused.append(f"{key[0]} / {key[1]} matched nothing in these reports")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("reports", nargs="+", type=Path)
    parser.add_argument("--exceptions", type=Path, default=Path(__file__).resolve().parents[1] / "security" / "trivy_exceptions.json")
    parser.add_argument("--today", type=date.fromisoformat, default=date.today())
    options = parser.parse_args(argv)
    files = reports(options.reports)
    if not files:
        print("trivy policy: no report found - refusing to pass without scanning", file=sys.stderr)
        return 2
    result = evaluate(files, options.exceptions, options.today)
    print(f"trivy policy: {len(files)} report(s), {result.critical} CRITICAL, {result.high} HIGH (HIGH is reported, not blocking)")
    for line in result.accepted:
        print(f"  ACCEPTED  {line}")
    for line in result.unused:
        print(f"  UNUSED    {line}")
    for line in result.violations:
        print(f"  BLOCKING  {line}")
    return 1 if result.violations else 0


if __name__ == "__main__":
    sys.exit(main())
