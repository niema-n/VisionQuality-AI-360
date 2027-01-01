"""Scoring of the light exploratory protocol: one human review, frozen AI proposals, targeted second look.

  light_review.py freeze-ai   --proposals P --out freeze.json
  light_review.py export-cvat --out SAMPLE_DIR --task ID --reviewer NAME --password-file F [--target human_decisions.json]
  light_review.py score       --out SAMPLE_DIR --human H.json --ai P --freeze freeze.json [--adjudication J.json]
Decisions are only ever read from files whose provenance is checked; this module never produces a human decision.
A human file says `kind: human`, the reviewer's name, the tool (`review_ui` or `cvat-export`), the rule version, the
SHA-256 of the sample manifest and the start and end time; the AI file says `kind: ai` and must match the SHA-256 frozen
before the comparison. The thresholds come from taxonomy_rules.json (`light_protocol`) and cannot be changed by an option:
30 boxes per class, at most 3 per class off the original class, no box undecided, `unclear` counting as off.
Verdicts: PASS, PENDING_SECOND_LOOK, FAIL, STOP_RULE_QUESTION (the disagreements cluster on one pair of classes, so the
rule, not noise, is in question) and INVALID_PROVENANCE. Only `PASS` is accepted by the preflight.
"""

# ruff: noqa: E501  (fmt: skip dict literals keep their natural width)
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
RULES = json.loads((HERE / "taxonomy_rules.json").read_text(encoding="utf-8"))
LIGHT = RULES["light_protocol"]
DECISIONS = {"bolt", "screw", "nut", "washer", "unclear", "not_a_fastener"}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_manifest(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def freeze_ai(proposals: Path, out: Path) -> dict:
    """Record the hash of the AI proposals before any comparison; the score refuses a file that differs."""
    document = json.loads(proposals.read_text(encoding="utf-8"))
    if "NOT a human validation" not in document.get("validation", ""):
        raise ValueError("the AI file must state that it is not a human validation")
    record = {"proposals_sha256": sha256(proposals), "frozen_utc": datetime.now(UTC).isoformat(),
              "rules_version": document.get("rules_version"), "images": len(document["images"])}  # fmt: skip
    out.write_text(json.dumps(record, indent=1), encoding="utf-8")
    return record


def provenance_problems(
    human: dict, manifest_sha: str, rows: list[dict], adopted: str, ai_reviewer: str = ""
) -> list[str]:
    problems = []
    name = str(human.get("reviewer", "")).strip()
    if human.get("kind") != "human":
        problems.append("the decisions are not declared `kind: human`")
    if not name or name.lower() in LIGHT["ai_names_refused_as_human"] or name.lower() == ai_reviewer.lower():
        problems.append(f"reviewer {name!r} is empty or looks like an AI or the AI reviewer")
    if human.get("tool") not in LIGHT["human_tools"]:
        problems.append(f"tool {human.get('tool')!r} is not one of {LIGHT['human_tools']}")
    if human.get("rules_version") != adopted:
        problems.append(f"rules version {human.get('rules_version')!r} is not the adopted {adopted!r}")
    if human.get("manifest_sha256") != manifest_sha:
        problems.append("the decisions were made on a different sample manifest")
    try:
        started, ended = datetime.fromisoformat(human["started_utc"]), datetime.fromisoformat(human["ended_utc"])
        if ended <= started:
            problems.append("ended before it started")
    except (KeyError, ValueError):
        problems.append("missing or unreadable start and end times")
    files = [d["file"] for d in human.get("decisions", [])]
    if sorted(files) != sorted(r["review_image"] for r in rows) or len(files) != len(set(files)):
        problems.append("the decisions do not cover every image exactly once")
    bad = [d["file"] for d in human.get("decisions", []) if d.get("decision") not in DECISIONS]
    if bad:
        problems.append(f"{len(bad)} boxes are undecided or have an unknown decision, e.g. {bad[:2]}")
    return problems


def score_light(manifest: list[dict], manifest_sha: str, human: dict, ai: dict, freeze: dict, ai_sha: str,
                adjudication: dict | None = None, adopted: str | None = None) -> dict:  # fmt: skip
    adopted = adopted or RULES["adopted"]
    problems = provenance_problems(human, manifest_sha, manifest, adopted, str(ai.get("reviewer", "")))
    if ai.get("kind", "ai") != "ai" and "NOT a human validation" not in ai.get("validation", ""):
        problems.append("the AI file is not marked as an AI proposal")
    if freeze.get("proposals_sha256") != ai_sha:
        problems.append("the AI proposals differ from the hash frozen before the comparison")
    if str(ai.get("rules_version", "")).split()[0] != adopted:
        problems.append("the AI proposals were not made under the adopted rule version")
    per_class = Counter(r["original_class"] for r in manifest)
    if any(per_class[c] != LIGHT["boxes_per_class"] for c in ("Bolt", "Screw")) or len(per_class) != 2:
        problems.append(f"the sample is not {LIGHT['boxes_per_class']} + {LIGHT['boxes_per_class']} boxes")
    report = {"light_protocol": True, "rules_version": adopted, "thresholds": {
        "boxes_per_class": LIGHT["boxes_per_class"], "max_disagree_per_class": LIGHT["max_disagree_per_class"]},
        "validation_scope": "academic exploration only; one human reviewer plus targeted second look"}  # fmt: skip
    if problems:
        return report | {"verdict": "INVALID_PROVENANCE: " + "; ".join(problems), "problems": problems}
    first = {d["file"]: d["decision"] for d in human["decisions"]}
    ai_by = {r["file"]: r["decision"] for r in ai["images"]}
    original = {r["review_image"]: r["original_class"].lower() for r in manifest}
    second_look = sorted(
        f for f in first if first[f] != original[f] or first[f] != ai_by.get(f) or ai_by.get(f) == "unclear"
    )
    adjudicated = {}
    if adjudication:
        adj_problems = provenance_problems(adjudication | {"decisions": [d for d in adjudication.get("decisions", [])]},
                                           manifest_sha, [{"review_image": d["file"]} for d in adjudication.get("decisions", [])],
                                           adopted)  # fmt: skip
        adj_problems = [p for p in adj_problems if "cover every image" not in p]
        if adj_problems:
            return report | {"verdict": "INVALID_PROVENANCE: adjudication: " + "; ".join(adj_problems)}
        adjudicated = {d["file"]: d["decision"] for d in adjudication["decisions"] if d["file"] in second_look}
    final = {f: adjudicated.get(f, first[f]) for f in first}
    pending = [f for f in second_look if f not in adjudicated]
    off = [(original[f], final[f]) for f in final if final[f] != original[f]]
    per = {c.lower(): sum(1 for o, _ in off if o == c.lower()) for c in ("Bolt", "Screw")}
    clustered = bool(off) and Counter(off).most_common(1)[0][1] / len(off) >= LIGHT["systematic_share"] and len(off) > 3
    over = any(v > LIGHT["max_disagree_per_class"] for v in per.values())
    if pending:
        verdict = f"PENDING_SECOND_LOOK: {len(pending)} boxes need a second human look"
    elif over:
        verdict = "STOP_RULE_QUESTION: the disagreements cluster on one pair of classes" if clustered else "FAIL"
    else:
        verdict = "PASS"
    agree = sum(1 for f in first if first[f] == ai_by.get(f))
    return report | {
        "verdict": verdict, "reviewer": human["reviewer"], "tool": human["tool"], "manifest_sha256": manifest_sha,
        "ai_proposals_sha256": ai_sha, "ai_frozen_utc": freeze.get("frozen_utc"), "boxes": len(first),
        "off_original_per_class_after_second_look": per, "disagreement_pairs": {f"{o}->{d}": n for (o, d), n in Counter(off).items()},
        "human_vs_ai_agreement": round(agree / len(first), 3), "second_look": second_look,
        "second_look_pending": pending, "adjudicated": len(adjudicated),
        "adjudicator": (adjudication or {}).get("reviewer"),
        "fast_review_warning": _fast(human),
    }  # fmt: skip


def _fast(human: dict) -> bool:
    try:
        seconds = (
            datetime.fromisoformat(human["ended_utc"]) - datetime.fromisoformat(human["started_utc"])
        ).total_seconds()
    except (KeyError, ValueError):
        return False
    return seconds / max(len(human.get("decisions", [])), 1) < LIGHT["min_seconds_per_image_warning"]


def export_cvat(out: Path, task: int, reviewer: str, password_file: Path, target: Path) -> dict:
    """Read a human reviewer's decisions back from CVAT. The reviewer name is what the person typed, the task id and the
    manifest hash are recorded; boxes still `undecided` stay undecided and make the score refuse."""
    from bolt_screw_review import fetch_decisions  # noqa: PLC0415

    state = json.loads((out / "cvat_state.json").read_text(encoding="utf-8"))
    if task not in state["tasks"]:
        raise ValueError(f"task {task} is not a human task of this sample")
    decisions = fetch_decisions(out, password_file)[task]
    now = datetime.now(UTC).isoformat()
    document = {"kind": "human", "reviewer": reviewer, "tool": "cvat-export", "rules_version": RULES["adopted"],
                "manifest_sha256": sha256(out / "review_manifest.csv"), "cvat_task": task,
                "started_utc": datetime.fromtimestamp((out / "cvat_state.json").stat().st_mtime, UTC).isoformat(), "ended_utc": now,
                "decisions": [{"file": f, "decision": d} for f, d in sorted(decisions.items())]}  # fmt: skip
    target.write_text(json.dumps(document, indent=1), encoding="utf-8")
    return {"written": str(target), "undecided": sum(1 for d in decisions.values() if d == "undecided")}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    f = sub.add_parser("freeze-ai")
    f.add_argument("--proposals", type=Path, required=True)
    f.add_argument("--out", type=Path, required=True)
    e = sub.add_parser("export-cvat")
    e.add_argument("--out", type=Path, required=True)
    e.add_argument("--task", type=int, required=True)
    e.add_argument("--reviewer", required=True)
    e.add_argument("--password-file", type=Path, required=True)
    e.add_argument("--target", type=Path)
    s = sub.add_parser("score")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--human", type=Path, required=True)
    s.add_argument("--ai", type=Path, required=True)
    s.add_argument("--freeze", type=Path, required=True)
    s.add_argument("--adjudication", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "freeze-ai":
            print(json.dumps(freeze_ai(args.proposals, args.out), indent=1))
            return 0
        if args.command == "export-cvat":
            sys.path.insert(0, str(HERE))
            target = args.target or args.out / "human_decisions.json"
            print(json.dumps(export_cvat(args.out, args.task, args.reviewer, args.password_file, target)))
            return 0
        manifest_path = args.out / "review_manifest.csv"
        adjudication = json.loads(args.adjudication.read_text(encoding="utf-8")) if args.adjudication else None
        report = score_light(read_manifest(manifest_path), sha256(manifest_path),
                             json.loads(args.human.read_text(encoding="utf-8")),
                             json.loads(args.ai.read_text(encoding="utf-8")),
                             json.loads(args.freeze.read_text(encoding="utf-8")), sha256(args.ai), adjudication)  # fmt: skip
        (args.out / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
        if report.get("second_look_pending"):
            (args.out / "second_look.txt").write_text("\n".join(report["second_look_pending"]) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=1))
        return 0 if report["verdict"] == "PASS" else 1
    except (OSError, ValueError, KeyError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
