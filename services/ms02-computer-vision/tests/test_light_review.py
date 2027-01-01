"""The light protocol scores only decisions with checked provenance, frozen AI proposals and fixed thresholds."""

import copy
import importlib.util
import json
import sys
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("light_review", Path(__file__).parents[1] / "tools" / "light_review.py")
lr = importlib.util.module_from_spec(spec)
sys.modules["light_review"] = lr
spec.loader.exec_module(lr)

MANIFEST = [{"review_image": f"B{i}", "original_class": "Bolt"} for i in range(30)] + [
    {"review_image": f"S{i}", "original_class": "Screw"} for i in range(30)
]


def human(change=None, wrong=(), reviewer="Alice"):
    decisions = [{"file": r["review_image"], "decision": r["original_class"].lower()} for r in MANIFEST]
    for d in decisions:
        if d["file"] in wrong:
            d["decision"] = "screw" if d["decision"] == "bolt" else "bolt"
    doc = {"kind": "human", "reviewer": reviewer, "tool": "review_ui", "rules_version": "v2",
           "manifest_sha256": "m" * 64, "started_utc": "2026-12-23T10:00:00+00:00",
           "ended_utc": "2026-12-23T10:30:00+00:00", "decisions": decisions}  # fmt: skip
    return doc | (change or {})


def ai(wrong=()):
    rows = [{"file": r["review_image"], "decision": r["original_class"].lower()} for r in MANIFEST]
    for r in rows:
        if r["file"] in wrong:
            r["decision"] = "screw" if r["decision"] == "bolt" else "bolt"
    return {"kind": "ai", "reviewer": "AI (Claude)", "validation": "AI proposal, NOT a human validation",
            "rules_version": "v2 (adopted)", "images": rows}  # fmt: skip


def run(h=None, a=None, freeze_ok=True, adjudication=None, manifest=MANIFEST):
    a = a or ai()
    freeze = {"proposals_sha256": "a" * 64 if freeze_ok else "b" * 64, "frozen_utc": "2026-12-23T09:00:00+00:00"}
    return lr.score_light(manifest, "m" * 64, h or human(), a, freeze, "a" * 64, adjudication, adopted="v2")


def test_a_clean_human_review_with_frozen_ai_proposals_passes():
    report = run()
    assert report["verdict"] == "PASS" and report["human_vs_ai_agreement"] == 1.0 and report["second_look"] == []
    assert (
        report["thresholds"] == {"boxes_per_class": 30, "max_disagree_per_class": 3} and report["rules_version"] == "v2"
    )


@pytest.mark.parametrize(
    "change,fragment",
    [
        ({"kind": "ai"}, "kind: human"),
        ({"reviewer": "Claude"}, "looks like an AI"),
        ({"reviewer": ""}, "empty"),
        ({"tool": "script"}, "tool"),
        ({"rules_version": "v1"}, "adopted"),
        ({"manifest_sha256": "x"}, "different sample"),
        ({"ended_utc": "2026-12-23T09:00:00+00:00"}, "ended before"),
        ({"started_utc": "nonsense"}, "unreadable"),
    ],
)
def test_provenance_faults_make_the_review_invalid(change, fragment):
    verdict = run(human(change))["verdict"]
    assert verdict.startswith("INVALID_PROVENANCE") and fragment in verdict


def test_missing_duplicated_or_undecided_boxes_and_a_wrong_sample_are_refused():
    doc = human()
    doc["decisions"] = doc["decisions"][:-1]
    assert "cover every image" in run(doc)["verdict"]
    doc = human()
    doc["decisions"][0]["decision"] = "undecided"
    assert "undecided" in run(doc)["verdict"]
    assert "boxes" in run(manifest=MANIFEST[:50])["verdict"] or "cover" in run(manifest=MANIFEST[:50])["verdict"]
    assert run(freeze_ok=False)["verdict"].startswith("INVALID") and "frozen" in run(freeze_ok=False)["verdict"]
    bad_ai = ai() | {"rules_version": "v1"}
    assert "adopted rule version" in run(a=bad_ai)["verdict"]


def test_the_ai_cannot_be_the_human_reviewer():
    assert run(human(reviewer="AI (Claude)"), ai())["verdict"].startswith("INVALID")
    assert (
        "AI reviewer" in run(human(reviewer="ai (claude)"), ai())["verdict"]
        or "looks like" in run(human(reviewer="ai (claude)"))["verdict"]
    )


def test_disagreements_open_a_second_look_and_the_verdict_waits_for_it():
    report = run(human(wrong={"B1"}))
    assert report["verdict"].startswith("PENDING_SECOND_LOOK") and report["second_look"] == ["B1"]
    only_ai = run(a=ai(wrong={"S3"}))
    assert only_ai["verdict"].startswith("PENDING_SECOND_LOOK") and only_ai["second_look"] == ["S3"]
    adjudication = human({"reviewer": "Bob", "decisions": [{"file": "S3", "decision": "screw"}]})
    assert run(a=ai(wrong={"S3"}), adjudication=adjudication)["verdict"] == "PASS"


def test_up_to_three_per_class_pass_four_fail_and_a_cluster_stops_for_a_rule_question():
    bolts = {f"B{i}" for i in range(3)}
    order = [r["review_image"] for r in MANIFEST]

    def adj(wrong):
        flipped = human(wrong=wrong)["decisions"]
        rows = [{"file": f, "decision": flipped[order.index(f)]["decision"]} for f in sorted(wrong)]
        return human({"reviewer": "Bob", "decisions": rows})

    assert run(human(wrong=bolts), ai(wrong=bolts), adjudication=adj(bolts))["verdict"] == "PASS"
    four = bolts | {"B9"}
    assert run(human(wrong=four), ai(wrong=four), adjudication=adj(four))["verdict"].startswith("STOP_RULE_QUESTION")
    mixed = {"B1", "B2", "B3", "S1", "S2", "S3", "S4"}
    assert run(human(wrong=mixed), ai(wrong=mixed), adjudication=adj(mixed))["verdict"] == "FAIL"


def test_freeze_records_the_hash_and_refuses_a_file_that_is_not_marked_as_ai(tmp_path):
    good = tmp_path / "ai.json"
    good.write_text(json.dumps(ai() | {"images": ai()["images"]}))
    record = lr.freeze_ai(good, tmp_path / "freeze.json")
    assert record["proposals_sha256"] == lr.sha256(good) and (tmp_path / "freeze.json").is_file()
    good.write_text(json.dumps({"validation": "validated by a human", "images": []}))
    with pytest.raises(ValueError):
        lr.freeze_ai(good, tmp_path / "x.json")
    assert copy.deepcopy(lr.LIGHT)["max_disagree_per_class"] == 3
