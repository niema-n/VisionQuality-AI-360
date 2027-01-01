"""The Trivy gate: fixable CRITICALs and unapproved or expired exceptions block; HIGH is reported only."""

# ruff: noqa: E501

import importlib.util
import json
import sys
from datetime import date
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("trivy_policy", Path(__file__).parents[1] / "trivy_policy.py")
policy = importlib.util.module_from_spec(SPEC)
sys.modules["trivy_policy"] = policy  # dataclasses resolve their module here
SPEC.loader.exec_module(policy)
REAL = Path(__file__).parents[2] / "security" / "trivy_exceptions.json"
TODAY = date(2027, 1, 15)


def vuln(identifier, package, severity="CRITICAL", fixed=""):
    return {"VulnerabilityID": identifier, "PkgName": package, "Severity": severity, "InstalledVersion": "1", "FixedVersion": fixed}


def report(tmp_path, *vulns, name="img.json"):
    path = tmp_path / name
    path.write_text(json.dumps({"Results": [{"Target": "image (debian 12)", "Vulnerabilities": list(vulns)}]}), encoding="utf-8")
    return path


def exceptions(tmp_path, **override):
    entry = {"id": "CVE-1", "package": "libx", "scope": "s", "justification": "j", "compensating_measures": "m",
             "added": "2026-12-31", "expires": "2027-03-31", "review": "r"} | override
    path = tmp_path / "exceptions.json"
    path.write_text(json.dumps({"max_days": 120, "exceptions": [entry]}), encoding="utf-8")
    return path


def test_approved_unfixed_critical_is_accepted_and_still_listed(tmp_path):
    result = policy.evaluate([report(tmp_path, vuln("CVE-1", "libx"))], exceptions(tmp_path), TODAY)
    assert not result.violations and len(result.accepted) == 1 and result.critical == 1


def test_fixable_critical_always_blocks_even_with_an_exception(tmp_path):
    result = policy.evaluate([report(tmp_path, vuln("CVE-1", "libx", fixed="2.0"))], exceptions(tmp_path), TODAY)
    assert any("fixable" in line for line in result.violations)


def test_new_critical_without_exception_blocks(tmp_path):
    result = policy.evaluate([report(tmp_path, vuln("CVE-2", "liby"))], exceptions(tmp_path), TODAY)
    assert any("without approved exception" in line for line in result.violations)


def test_expired_exception_blocks_again(tmp_path):
    result = policy.evaluate([report(tmp_path, vuln("CVE-1", "libx"))], exceptions(tmp_path), date(2027, 4, 1))
    assert any("expired" in line for line in result.violations)


def test_exception_must_be_limited_and_explained(tmp_path):
    long_lived = policy.evaluate([report(tmp_path, vuln("CVE-1", "libx"))], exceptions(tmp_path, expires="2028-12-31"), TODAY)
    assert any("maximum" in line for line in long_lived.violations)
    unexplained = policy.evaluate([report(tmp_path, vuln("CVE-1", "libx"))], exceptions(tmp_path, justification=""), TODAY)
    assert any("missing" in line for line in unexplained.violations)


def test_high_is_counted_not_blocking_and_unused_exceptions_are_reported(tmp_path):
    result = policy.evaluate([report(tmp_path, vuln("CVE-9", "libz", severity="HIGH", fixed="3"))], exceptions(tmp_path), TODAY)
    assert result.high == 1 and not result.violations and result.unused


def test_no_report_means_no_pass(tmp_path):
    empty = tmp_path / "reports"
    empty.mkdir()
    assert policy.main([str(empty), "--exceptions", str(exceptions(tmp_path))]) == 2


def test_an_exception_limited_by_applies_to_covers_only_its_component(tmp_path):
    only = exceptions(tmp_path, applies_to=["studio-workbench"])
    inside = policy.evaluate([report(tmp_path, vuln("CVE-1", "libx"), name="trivy_vq360-studio-workbench_net18.json")], only, TODAY)
    assert not inside.violations and inside.accepted
    outside = policy.evaluate([report(tmp_path, vuln("CVE-1", "libx"), name="trivy_vq360-ms07_net12.json")], only, TODAY)
    assert any("does not cover" in line for line in outside.violations)


def test_the_real_exceptions_are_the_documented_ones_and_valid():
    data = json.loads(REAL.read_text(encoding="utf-8"))
    assert {(e["id"], e["package"]) for e in data["exceptions"]} == {
        ("CVE-2025-7458", "libsqlite3-0"), ("CVE-2023-45853", "zlib1g"), ("CVE-2026-120506", "orjson"), ("CVE-2026-6653", "libxml2"),
    }
    approved, problems = policy.load_exceptions(REAL, date(2027, 1, 15))
    assert len(approved) == 4 and not problems
    # the two exceptions added in L17.A.2-pre are limited to their component, never global
    assert approved[("CVE-2026-120506", "orjson")]["applies_to"] and approved[("CVE-2026-6653", "libxml2")]["applies_to"]
    assert all(e["expires"] == "2027-03-31" for e in data["exceptions"])


def test_a_missing_or_broken_report_blocks(tmp_path):
    bad = tmp_path / "broken.json"
    bad.write_text("{not json", encoding="utf-8")
    result = policy.evaluate([bad, tmp_path / "absent.json"], exceptions(tmp_path), TODAY)
    assert len(result.violations) == 2 and all("never passes" in line for line in result.violations)
