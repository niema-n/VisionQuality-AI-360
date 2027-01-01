"""The Colab notebook is gated, unexecuted and embeds the tested metrics module unchanged."""

import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).parents[3]
NOTEBOOK = REPO / "evidence" / "ms02-l15c" / "colab_yolo_fasteners.ipynb"
TEMPLATE = REPO / "evidence" / "ms02-l15c" / "qualification-yolo-fasteners.template.json"
pytestmark = pytest.mark.skipif(not NOTEBOOK.exists(), reason="notebook not present in this checkout")


def cells():
    return json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"]


def code_cells():
    return ["".join(c["source"]) for c in cells() if c["cell_type"] == "code"]


def test_no_cell_has_output_or_execution_count():
    assert all(not c.get("outputs") and c.get("execution_count") is None for c in cells() if c["cell_type"] == "code")


def test_every_code_cell_compiles_once_notebook_magics_are_removed():
    for source in code_cells():
        if source.startswith("%%writefile"):
            source = source.split("\n", 1)[1]
        compile(re.sub(r"^%pip.*$", "pass", source, flags=re.M), "cell", "exec")


def test_embedded_metrics_module_is_identical_to_the_tested_one():
    embedded = next(s for s in code_cells() if s.startswith("%%writefile /content/yolo_eval.py"))
    module = (REPO / "services" / "ms02-computer-vision" / "tools" / "yolo_eval.py").read_text(encoding="utf-8")
    assert embedded.split("\n", 1)[1].strip() == module.strip()


def run_gate(tmp_path, receipt):
    (tmp_path / "qualification.json").write_text(json.dumps(receipt))
    source = code_cells()[0].replace("/content/qualification.json", str(tmp_path / "qualification.json"))
    exec(compile(source, "gate", "exec"), {})  # noqa: S102


def test_the_gate_stops_the_notebook_for_the_no_go_template_and_for_each_missing_field(tmp_path):
    template = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    with pytest.raises(RuntimeError, match="gates not passed"):
        run_gate(tmp_path, template)
    go = {k: "GO" for k in ("decision", "taxonomy_signoff", "source_rights_review", "webcam_independence_review",
                            "partition_leakage_check", "sample_sufficiency_review", "thresholds_signed",
                            "ultralytics_license_review")}  # fmt: skip
    go |= {"class_map": ["Bolt", "Nut", "Screw", "Washer"], "approved_bundle_sha256": "a" * 64, "assignments_sha256": "b" * 64,  # noqa: E501
           "groups_sha256": "c" * 64, "webcam_eval_only": True, "commercial_use": False, "stage": "webcam_only",
           "thresholds": {"min_recall_per_class": 0.8, "min_precision_per_class": 0.8, "max_latency_ms_p95": 100}}  # fmt: skip  # noqa: E501
    run_gate(tmp_path, go)
    for key in ("taxonomy_signoff", "partition_leakage_check", "webcam_independence_review"):
        with pytest.raises(RuntimeError):
            run_gate(tmp_path, {**go, key: "PENDING"})
    with pytest.raises(AssertionError, match="webcam"):
        run_gate(tmp_path, {**go, "webcam_eval_only": False})
    with pytest.raises(AssertionError, match="non-commercial"):
        run_gate(tmp_path, {**go, "commercial_use": True, "non_commercial_sources": ["mvtec_screws"]})
    with pytest.raises(AssertionError, match="commercial use"):
        run_gate(tmp_path, {**go, "commercial_use": None})


def test_the_test_cell_requires_approval_and_a_bound_frozen_threshold():
    test_cell = next(s for s in code_cells() if "test (once)" in s)
    assert "test_evaluation_approved') is True" in test_cell and "frozen_sha256" in test_cell


def test_template_is_no_go_with_every_field_pending():
    template = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    assert template["decision"] == "NO-GO" and template["test_evaluation_approved"] is False
    assert template["approved_bundle_sha256"] is None and template["non_commercial_sources"] == ["mvtec_screws"]
