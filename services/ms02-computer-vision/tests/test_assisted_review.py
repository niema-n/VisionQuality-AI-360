"""The assisted review pre-fills decisions, sends a short blind queue to a person, never claims independence."""

import csv
import importlib.util
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "tools"))
import assisted_review as ar  # noqa: E402
import test_exploratory as te  # noqa: E402
import test_light_review as tl  # noqa: E402

lr = ar.lr


@pytest.fixture
def sample(tmp_path):
    rows = [
        {
            "review_image": r["review_image"],
            "original_class": r["original_class"],
            "xtl": 1,
            "ytl": 1,
            "xbr": 2,
            "ybr": 2,
        }
        for r in tl.MANIFEST
    ]
    with (tmp_path / "review_manifest.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return tmp_path


def proposals(tmp_path, weak=(), wrong=(), unclear=()):
    images = []
    for r in tl.MANIFEST:
        f, original = r["review_image"], r["original_class"].lower()
        decision = (
            "unclear" if f in unclear else ("screw" if original == "bolt" else "bolt") if f in wrong else original
        )
        images.append(
            {
                "file": f,
                "decision": decision,
                "cue": "none",
                "confidence": "low" if f in weak or f in unclear else "high",
                "note": "n",
            }
        )
    path = tmp_path / "frozen.json"
    path.write_text(json.dumps({"kind": "ai", "validation": "AI proposal, NOT a human validation", "images": images}))
    return path


def test_only_uncertain_low_confidence_or_disagreeing_boxes_need_a_person_plus_an_audit(sample, tmp_path):
    frozen = proposals(tmp_path, weak={"B3"}, wrong={"S4"}, unclear={"S5"})
    summary = ar.build(sample, frozen, None)
    document = json.loads((sample / "assisted_review.json").read_text(encoding="utf-8"))
    assert (
        document["kind"] == "ai_assisted"
        and document["independent"] is False
        and "NOT INDEPENDENT" in document["label"]
    )
    assert document["arbitration"] == ["B3", "S4", "S5"] and summary["arbitrate"] == 3 and summary["auto"] == 57
    audit = document["audit"]
    assert len(audit) == 10 and sum(1 for f in audit if f.startswith("B")) == 5
    assert not {"SC-001.jpg", "SC-002.jpg", "B3", "S4", "S5"} & set(audit)
    queue = (sample / "arbitration_queue.txt").read_text().split()
    assert set(queue) == set(audit) | {"B3", "S4", "S5"} and summary["protocol_status"] in {"proposed", "adopted"}


def test_a_reexamination_replaces_only_the_boxes_it_lists_and_keeps_the_old_decision(sample, tmp_path):
    frozen = proposals(tmp_path, weak={"B3"})
    reexam = tmp_path / "re.json"
    reexam.write_text(
        json.dumps(
            {"images": [{"file": "B3", "decision": "bolt", "cue": "none", "confidence": "high", "note": "zoomed"}]}
        )
    )
    ar.build(sample, frozen, reexam)
    document = json.loads((sample / "assisted_review.json").read_text(encoding="utf-8"))
    row = next(i for i in document["items"] if i["file"] == "B3")
    assert row["basis"] == "reexamined" and row["status"] == "auto" and document["arbitration"] == []
    assert document["reexamination_sha256"] and document["frozen_proposals_sha256"]


def human_file(sample, document, changes=None, **override):
    queue = sorted(set(document["arbitration"]) | set(document["audit"]))
    ai = {i["file"]: i["decision"] for i in document["items"]}
    decisions = [{"file": f, "decision": (changes or {}).get(f, ai[f])} for f in queue]
    base = {"kind": "human", "reviewer": "Alice", "tool": "review_ui", "rules_version": "v2",
            "manifest_sha256": lr.sha256(sample / "review_manifest.csv"), "started_utc": "2026-12-23T10:00:00+00:00",
            "ended_utc": "2026-12-23T10:05:00+00:00", "decisions": decisions}  # fmt: skip
    return base | override


def score(sample, human):
    document = json.loads((sample / "assisted_review.json").read_text(encoding="utf-8"))
    return ar.score_assisted(
        lr.read_manifest(sample / "review_manifest.csv"),
        lr.sha256(sample / "review_manifest.csv"),
        document,
        human,
        "v2",
    )


def test_pass_assisted_audit_failure_and_provenance_are_scored_and_never_independent(sample, tmp_path):
    ar.build(sample, proposals(tmp_path, weak={"B3"}), None)
    document = json.loads((sample / "assisted_review.json").read_text(encoding="utf-8"))
    report = score(sample, human_file(sample, document))
    assert (
        report["verdict"] == "PASS_ASSISTED" and report["independent"] is False and "NOT INDEPENDENT" in report["label"]
    )
    assert (
        report["decided_by_person"] == 11
        and report["accepted_from_ai"] == 49
        and report["protocol_status"] in {"proposed", "adopted"}
    )
    audit = document["audit"]
    flipped = {f: ("screw" if f.startswith("B") else "bolt") for f in audit[:2]}
    assert score(sample, human_file(sample, document, flipped))["verdict"].startswith("AUDIT_FAIL")
    one = {audit[0]: flipped[audit[0]]}
    assert score(sample, human_file(sample, document, one))["audit_contradictions"] == [audit[0]]
    assert score(sample, human_file(sample, document, kind="ai"))["verdict"].startswith("INVALID_PROVENANCE")
    assert score(sample, human_file(sample, document, reviewer="Claude"))["verdict"].startswith("INVALID_PROVENANCE")
    incomplete = human_file(sample, document)
    incomplete["decisions"] = incomplete["decisions"][:-1]
    assert "cover every image" in score(sample, incomplete)["verdict"]


built = te.built
needs_evidence = pytest.mark.skipif(
    not te.TEMPLATE.exists(), reason="L15C evidence (qualification template) is not part of the delivery snapshot"
)


@needs_evidence
def test_the_preflight_refuses_pass_assisted_until_the_owner_adopts_the_protocol(built, tmp_path, monkeypatch):
    out, *_ = built
    pf_spec = importlib.util.spec_from_file_location(
        "exploratory_preflight", HERE.parent / "tools" / "exploratory_preflight.py"
    )
    pf = importlib.util.module_from_spec(pf_spec)
    sys.modules["exploratory_preflight"] = pf
    pf_spec.loader.exec_module(pf)
    draft = json.loads((out / "qualification.draft.json").read_text(encoding="utf-8"))
    receipt = (
        draft
        | {g: "GO" for g in pf.cr.EXPLORATORY_GATES}
        | {"sources_admitted": [*draft["sources_admitted"], "roboflow_mechanical_fasteners"]}
    )
    path = tmp_path / "q.json"
    path.write_text(json.dumps(receipt))
    spot = tmp_path / "spot.json"
    spot.write_text(json.dumps({"verdict": "PASS_ASSISTED"}))
    rules = json.loads((pf.HERE / "taxonomy_rules.json").read_text(encoding="utf-8"))
    rules["assisted_protocol"]["status"] = "proposed"  # the real file says `adopted` since 2026-12-23
    (tmp_path / "taxonomy_rules.json").write_text(json.dumps(rules), encoding="utf-8")
    monkeypatch.setattr(pf, "HERE", tmp_path)
    report = pf.preflight(out / "bundle.zip", path, spot_report=spot)
    assert any("assisted protocol is not adopted" in p for p in report["pending"]) and not report["ready"]


def delegated_file(sample, document, changes=None, **override):
    queue = sorted(set(document["arbitration"]) | set(document["audit"]))
    ai = {i["file"]: i["decision"] for i in document["items"]}
    base = {"kind": "ai_arbitration_owner_delegated", "independent": False, "human_validation": False,
            "arbiter": "AI assistant at the owner's request", "tool": "visual inspection",
            "manifest_sha256": lr.sha256(sample / "review_manifest.csv"),
            "decisions": [{"file": f, "decision": (changes or {}).get(f, ai[f])} for f in queue]}  # fmt: skip
    return base | override


def score_delegated(sample, delegated, rules=None):
    document = json.loads((sample / "assisted_review.json").read_text(encoding="utf-8"))
    return ar.score_delegated(
        lr.read_manifest(sample / "review_manifest.csv"),
        lr.sha256(sample / "review_manifest.csv"),
        document,
        delegated,
        rules,
    )


def test_the_ai_delegated_arbitration_has_its_own_status_and_is_never_a_human_or_independent_pass(sample, tmp_path):
    ar.build(sample, proposals(tmp_path, weak={"B3"}), None)
    document = json.loads((sample / "assisted_review.json").read_text(encoding="utf-8"))
    report = score_delegated(sample, delegated_file(sample, document))
    assert report["verdict"] == "AI_DELEGATED_EXPLORATORY_ACCEPTED" and report["verdict"] != "PASS_ASSISTED"
    assert report["independent"] is False and report["human_validation"] is False
    assert report["final_qualification_eligible"] is False and "NOT A HUMAN VALIDATION" in report["label"]
    assert report["decided_by_ai_arbiter"] == 11 and report["accepted_from_frozen_ai"] == 49
    audit = document["audit"]
    flipped = {f: ("screw" if f.startswith("B") else "bolt") for f in audit[:2]}
    assert score_delegated(sample, delegated_file(sample, document, flipped))["verdict"].startswith("AUDIT_FAIL")
    one = {audit[0]: flipped[audit[0]]}
    assert score_delegated(sample, delegated_file(sample, document, one))["audit_contradictions"] == [audit[0]]
    # provenance: a human claim, an independence claim, a missing image or an other sample are all refused
    for bad in ({"kind": "human"}, {"human_validation": True}, {"independent": True}, {"manifest_sha256": "0" * 64}):
        assert score_delegated(sample, delegated_file(sample, document, **bad))["verdict"].startswith(
            "INVALID_PROVENANCE"
        )
    short = delegated_file(sample, document)
    short["decisions"] = short["decisions"][:-1]
    assert "exactly once" in score_delegated(sample, short)["verdict"]
    # without the owner's acceptance the status stays pending
    pending = score_delegated(sample, delegated_file(sample, document), {"status": "proposed"})
    assert pending["verdict"] == "AI_DELEGATED_PENDING_OWNER_ACCEPTANCE"


@needs_evidence
def test_the_preflight_accepts_the_delegated_status_for_an_exploratory_receipt_only(built, tmp_path):
    out, *_ = built
    pf_spec = importlib.util.spec_from_file_location(
        "exploratory_preflight", HERE.parent / "tools" / "exploratory_preflight.py"
    )
    pf = importlib.util.module_from_spec(pf_spec)
    sys.modules["exploratory_preflight"] = pf
    pf_spec.loader.exec_module(pf)
    draft = json.loads((out / "qualification.draft.json").read_text(encoding="utf-8"))
    receipt = (
        draft
        | {g: "GO" for g in pf.cr.EXPLORATORY_GATES}
        | {"sources_admitted": [*draft["sources_admitted"], "roboflow_mechanical_fasteners"]}
    )
    path = tmp_path / "q.json"
    path.write_text(json.dumps(receipt))
    spot = tmp_path / "spot.json"
    spot.write_text(json.dumps({"verdict": "AI_DELEGATED_EXPLORATORY_ACCEPTED"}))
    report = pf.preflight(out / "bundle.zip", path, spot_report=spot)
    assert not any("AI-delegated" in p or "bolt_screw_spot_check" in p for p in report["pending"])
    # a pending or unknown delegated verdict is not accepted
    spot.write_text(json.dumps({"verdict": "AI_DELEGATED_PENDING_OWNER_ACCEPTANCE"}))
    assert any("no PASS report" in p for p in pf.preflight(out / "bundle.zip", path, spot_report=spot)["pending"])
    # a non-exploratory (final qualification) receipt is blocked whatever the verdict
    spot.write_text(json.dumps({"verdict": "AI_DELEGATED_EXPLORATORY_ACCEPTED"}))
    path.write_text(json.dumps(receipt | {"stage": "final", "qualification": True}))
    final = pf.preflight(out / "bundle.zip", path, spot_report=spot)
    assert not final["ready"] and any("not an exploratory one" in b for b in final["blocking"])
