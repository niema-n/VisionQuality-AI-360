# ruff: noqa: E501  (fmt: skip dict literals keep their natural width)
"""AI-assisted review of a spot-check sample: pre-filled decisions, a short human queue and an audit, explicitly NOT independent.

  assisted_review.py build --out SAMPLE_DIR --proposals FROZEN.json --reexam REEXAM.json
  assisted_review.py score --out SAMPLE_DIR --arbitration adjudication.json
  assisted_review.py score-delegated --out SAMPLE_DIR --delegated adjudication_ai_delegated.json
`build` merges the frozen AI proposals with a re-examination file that overrides only the boxes the AI looked at again,
marks each box `auto` (high confidence and no sign of a problem) or `arbitrate` (unclear, low confidence, or the AI
disagrees with the original class), draws a deterministic audit sample of `auto` boxes (half Bolt, half Screw, never the
boxes that received outside assistance), and writes assisted_review.json (kind `ai_assisted`, never `human`) and
arbitration_queue.txt: the only images a person has to decide (with review_ui_server.py --only-file, blind).
`score` reads the person's decisions (provenance checked as for the light protocol) and reports: boxes still off the
original class after arbitration, and how often the person contradicted an AI-accepted box in the audit. Verdict
PASS_ASSISTED only if the thresholds of taxonomy_rules.json (`assisted_protocol`) hold; the preflight accepts it only once
that protocol's status is `adopted` by the owner. The report says in every case that it is not independent.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import light_review as lr  # noqa: E402

ASSISTED = lr.RULES["assisted_protocol"]
LABEL = "AI-ASSISTED REVIEW, NOT INDEPENDENT, NOT A FULL HUMAN REVIEW"
DELEGATED = lr.RULES["ai_delegated_exploratory"]
DELEGATED_LABEL = "AI-DELEGATED ARBITRATION, NOT INDEPENDENT, NOT A HUMAN VALIDATION, EXPLORATORY ONLY"
DELEGATED_VERDICT = DELEGATED["verdict"]


def merge(frozen: dict, reexam: dict | None) -> dict[str, dict]:
    """File -> effective AI proposal; a re-examination row replaces the frozen row and keeps the old decision."""
    effective = {r["file"]: dict(r, source="frozen") for r in frozen["images"]}
    for row in (reexam or {}).get("images", []):
        before = effective[row["file"]]
        effective[row["file"]] = dict(
            row, source="reexamined", frozen_decision=before["decision"], frozen_confidence=before["confidence"]
        )
    return effective


def classify(manifest: list[dict], effective: dict[str, dict]) -> dict[str, dict]:
    status = {}
    for row in manifest:
        ai = effective[row["review_image"]]
        reason = None
        if ai["decision"] == "unclear":
            reason = "AI could not decide"
        elif ai["confidence"] != "high":
            reason = "AI confidence is not high"
        elif ai["decision"] != row["original_class"].lower():
            reason = "AI disagrees with the original class with high confidence (possible label error)"
        status[row["review_image"]] = {"status": "arbitrate" if reason else "auto", "reason": reason}
    return status


def audit_sample(manifest: list[dict], status: dict[str, dict], excluded: set[str]) -> list[str]:
    rng = random.Random(f"{ASSISTED['audit_seed']}-audit")
    picked = []
    for klass in ("Bolt", "Screw"):
        pool = sorted(r["review_image"] for r in manifest if r["original_class"] == klass
                      and status[r["review_image"]]["status"] == "auto" and r["review_image"] not in excluded)  # fmt: skip
        rng.shuffle(pool)
        picked += pool[: ASSISTED["audit_per_class"]]
    return sorted(picked)


def build(out: Path, proposals: Path, reexam: Path | None) -> dict:
    manifest_path = out / "review_manifest.csv"
    manifest = lr.read_manifest(manifest_path)
    effective = merge(
        json.loads(proposals.read_text(encoding="utf-8")),
        json.loads(reexam.read_text(encoding="utf-8")) if reexam else None,
    )
    status = classify(manifest, effective)
    outside = set(ASSISTED["external_assistance"]["images"])
    audit = audit_sample(manifest, status, outside)
    items = []
    for row in manifest:
        name = row["review_image"]
        ai = effective[name]
        items.append({"file": name, "decision": ai["decision"], "cue": ai["cue"], "note": ai["note"], "confidence": ai["confidence"],
                      "basis": ai["source"], "status": status[name]["status"], "reason": status[name]["reason"],
                      "audit": name in audit, "outside_assistance": ASSISTED["external_assistance"]["by"] if name in outside else None})  # fmt: skip
    queue = sorted({i["file"] for i in items if i["status"] == "arbitrate"} | set(audit))
    document = {"kind": "ai_assisted", "label": LABEL, "independent": False, "rules_version": lr.RULES["adopted"],
                "manifest_sha256": lr.sha256(manifest_path), "frozen_proposals_sha256": lr.sha256(proposals),
                "reexamination_sha256": lr.sha256(reexam) if reexam else None, "protocol_status": ASSISTED["status"],
                "outside_assistance": ASSISTED["external_assistance"], "items": items, "audit": audit,
                "arbitration": sorted(i["file"] for i in items if i["status"] == "arbitrate")}  # fmt: skip
    (out / "assisted_review.json").write_text(json.dumps(document, indent=1), encoding="utf-8")
    (out / "arbitration_queue.txt").write_text("\n".join(queue) + "\n", encoding="utf-8")
    return {"auto": sum(1 for i in items if i["status"] == "auto"), "arbitrate": len(document["arbitration"]), "audit": len(audit), "queue_for_human": len(queue),
            "protocol_status": ASSISTED["status"]}  # fmt: skip


def score_assisted(
    manifest: list[dict], manifest_sha: str, assisted: dict, human: dict, adopted: str | None = None
) -> dict:
    adopted = adopted or lr.RULES["adopted"]
    base = {"label": LABEL, "independent": False, "protocol_status": ASSISTED["status"], "rules_version": adopted,
            "thresholds": {k: ASSISTED[k] for k in ("max_disagree_per_class", "audit_per_class", "max_audit_disagree")}}  # fmt: skip
    queue = sorted(set(assisted["arbitration"]) | set(assisted["audit"]))
    rows = [{"review_image": f} for f in queue]
    problems = lr.provenance_problems(human, manifest_sha, rows, adopted)
    if assisted.get("kind") != "ai_assisted" or assisted.get("manifest_sha256") != manifest_sha:
        problems.append("the assisted file is not an ai_assisted file of this sample")
    if problems:
        return base | {"verdict": "INVALID_PROVENANCE: " + "; ".join(problems)}
    by_human = {d["file"]: d["decision"] for d in human["decisions"]}
    ai = {i["file"]: i["decision"] for i in assisted["items"]}
    original = {r["review_image"]: r["original_class"].lower() for r in manifest}
    final = {f: by_human.get(f, ai[f]) for f in ai}
    off = [(original[f], final[f]) for f in final if final[f] != original[f]]
    per = {c.lower(): sum(1 for o, _ in off if o == c.lower()) for c in ("Bolt", "Screw")}
    audit_off = sorted(f for f in assisted["audit"] if by_human[f] != ai[f])
    over = any(v > ASSISTED["max_disagree_per_class"] for v in per.values())
    clustered = (
        bool(off) and Counter(off).most_common(1)[0][1] / len(off) >= lr.LIGHT["systematic_share"] and len(off) > 3
    )
    if len(audit_off) > ASSISTED["max_audit_disagree"]:
        verdict = f"AUDIT_FAIL: the person contradicted {len(audit_off)} AI-accepted boxes of {len(assisted['audit'])}; a full human review is needed"
    elif over:
        verdict = "STOP_RULE_QUESTION" if clustered else "FAIL"
    else:
        verdict = "PASS_ASSISTED"
    return base | {"verdict": verdict, "reviewer": human["reviewer"], "tool": human["tool"], "boxes": len(final), "decided_by_person": len(by_human),
                   "accepted_from_ai": len(final) - len(by_human), "off_original_per_class": per, "audit_contradictions": audit_off,
                   "audit_size": len(assisted["audit"]), "outside_assistance": assisted["outside_assistance"],
                   "manifest_sha256": manifest_sha, "assisted_file_sha256": hashlib.sha256(json.dumps(assisted, sort_keys=True).encode()).hexdigest()}  # fmt: skip


def score_delegated(
    manifest: list[dict], manifest_sha: str, assisted: dict, delegated: dict, rules: dict | None = None
) -> dict:
    """Score an arbitration made by an AI at the owner's request. Never `PASS_ASSISTED`, never independent, never human."""
    rules = rules or DELEGATED
    base = {"label": DELEGATED_LABEL, "independent": False, "human_validation": False, "final_qualification_eligible": False,
            "owner_acceptance": rules.get("status"), "thresholds": {k: ASSISTED[k] for k in ("max_disagree_per_class", "max_audit_disagree")}}  # fmt: skip
    queue = sorted(set(assisted["arbitration"]) | set(assisted["audit"]))
    problems = []
    if delegated.get("kind") != "ai_arbitration_owner_delegated":
        problems.append("the file is not an ai_arbitration_owner_delegated file")
    if delegated.get("human_validation") is not False or delegated.get("independent") is not False:
        problems.append("the file must state human_validation false and independent false")
    if delegated.get("manifest_sha256") != manifest_sha or assisted.get("manifest_sha256") != manifest_sha:
        problems.append("the manifest hash differs from this sample")
    files = [d.get("file") for d in delegated.get("decisions", [])]
    if sorted(files) != queue:
        problems.append("the decisions must cover every image of the queue exactly once")
    if any(d.get("decision") not in {"bolt", "screw"} for d in delegated.get("decisions", [])):
        problems.append("every decision must be bolt or screw")
    if assisted.get("kind") != "ai_assisted":
        problems.append("the assisted file is not an ai_assisted file of this sample")
    if problems:
        return base | {"verdict": "INVALID_PROVENANCE: " + "; ".join(problems)}
    by_ai_arbiter = {d["file"]: d["decision"] for d in delegated["decisions"]}
    frozen = {i["file"]: i["decision"] for i in assisted["items"]}
    original = {r["review_image"]: r["original_class"].lower() for r in manifest}
    final = {f: by_ai_arbiter.get(f, frozen[f]) for f in frozen}
    off = [(original[f], final[f]) for f in final if final[f] != original[f]]
    per = {c.lower(): sum(1 for o, _ in off if o == c.lower()) for c in ("Bolt", "Screw")}
    audit_off = sorted(f for f in assisted["audit"] if by_ai_arbiter[f] != frozen[f])
    if len(audit_off) > ASSISTED["max_audit_disagree"]:
        verdict = f"AUDIT_FAIL: the AI arbiter contradicted {len(audit_off)} accepted boxes of {len(assisted['audit'])}; a human review is needed"
    elif any(v > ASSISTED["max_disagree_per_class"] for v in per.values()):
        verdict = "FAIL"
    elif rules.get("status") != "accepted":
        verdict = "AI_DELEGATED_PENDING_OWNER_ACCEPTANCE"
    else:
        verdict = DELEGATED_VERDICT
    return base | {"verdict": verdict, "arbiter": delegated.get("arbiter"), "tool": delegated.get("tool"), "boxes": len(final),
                   "decided_by_ai_arbiter": len(by_ai_arbiter), "accepted_from_frozen_ai": len(final) - len(by_ai_arbiter),
                   "off_original_per_class": per, "audit_contradictions": audit_off, "audit_size": len(assisted["audit"]),
                   "outside_assistance": assisted["outside_assistance"], "manifest_sha256": manifest_sha,
                   "delegated_file_sha256": hashlib.sha256(json.dumps(delegated, sort_keys=True).encode()).hexdigest()}  # fmt: skip


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build")
    b.add_argument("--out", type=Path, required=True)
    b.add_argument("--proposals", type=Path, required=True)
    b.add_argument("--reexam", type=Path)
    s = sub.add_parser("score")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--arbitration", type=Path, required=True)
    d = sub.add_parser("score-delegated")
    d.add_argument("--out", type=Path, required=True)
    d.add_argument("--delegated", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "score-delegated":
            path = args.out / "review_manifest.csv"
            assisted = json.loads((args.out / "assisted_review.json").read_text(encoding="utf-8"))
            report = score_delegated(lr.read_manifest(path), lr.sha256(path), assisted, json.loads(args.delegated.read_text(encoding="utf-8")))  # fmt: skip
            (args.out / "report_ai_delegated.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
            print(json.dumps(report, indent=1))
            return 0 if report["verdict"] == DELEGATED_VERDICT else 1
        if args.command == "build":
            print(json.dumps(build(args.out, args.proposals, args.reexam), indent=1))
            return 0
        path = args.out / "review_manifest.csv"
        report = score_assisted(lr.read_manifest(path), lr.sha256(path), json.loads((args.out / "assisted_review.json").read_text(encoding="utf-8")),
                                json.loads(args.arbitration.read_text(encoding="utf-8")))  # fmt: skip
        (args.out / "report_assisted.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
        print(json.dumps(report, indent=1))
        return 0 if report["verdict"] == "PASS_ASSISTED" else 1
    except (OSError, ValueError, KeyError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
