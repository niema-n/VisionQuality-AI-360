"""The preflight blocks on technical faults, lists every unsigned gate and never signs anything."""

import importlib.util
import json
import sys
import zipfile
from pathlib import Path

import pytest

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import test_exploratory as te  # noqa: E402  (its fixtures and helpers)

TOOLS = Path(__file__).parents[1] / "tools"
spec = importlib.util.spec_from_file_location("exploratory_preflight", TOOLS / "exploratory_preflight.py")
pf = importlib.util.module_from_spec(spec)
sys.modules["exploratory_preflight"] = pf
spec.loader.exec_module(pf)
pytestmark = pytest.mark.skipif(not te.NOTEBOOK.exists(), reason="notebook not present in this checkout")
built = te.built


def paths(out):
    receipt = out / "qualification.draft.json"
    return out / "bundle.zip", receipt


def test_an_unsigned_draft_is_not_ready_and_lists_every_pending_gate_without_blocking(built):
    out, *_ = built
    zip_path, receipt = paths(out)
    report = pf.preflight(zip_path, receipt, out / "assignments_exploratory.csv", te.NOTEBOOK)
    assert report["blocking"] == [] and report["ready"] is False
    pending = " ".join(report["pending"])
    for gate in ("decision", "exploratory_training_authorized", "source_rights_review", "ultralytics_license_review",
                 "washer_strategy_review"):
        assert gate in pending
    assert report["info"]["per_split"] == {"train": 2, "valid": 2} and report["info"]["notebook_cells"] == 17


def signed(out, tmp_path, **change):
    draft = json.loads((out / "qualification.draft.json").read_text(encoding="utf-8"))
    draft |= {g: "GO" for g in pf.cr.EXPLORATORY_GATES} | change
    path = tmp_path / "qualification.json"
    path.write_text(json.dumps(draft))
    return path


def test_a_fully_signed_receipt_is_ready_only_with_a_pass_report_when_the_mechanical_set_is_in(built, tmp_path):
    out, *_ = built
    zip_path, _ = paths(out)
    receipt = signed(out, tmp_path, sources_admitted=["mendeley_bolts", "mvtec_screws"])
    assert pf.preflight(zip_path, receipt)["ready"] is True
    everything = ["mendeley_bolts", "mvtec_screws", "roboflow_mechanical_fasteners"]
    with_set = signed(out, tmp_path, sources_admitted=everything)
    report = pf.preflight(zip_path, with_set)
    assert not report["ready"] and "no PASS report" in " ".join(report["pending"])
    spot = tmp_path / "report.json"
    spot.write_text(json.dumps({"verdict": "PASS: both classes within the tolerance"}))
    assert pf.preflight(zip_path, with_set, spot_report=spot)["ready"] is True
    spot.write_text(json.dumps({"verdict": "FAIL: relabel"}))
    assert not pf.preflight(zip_path, with_set, spot_report=spot)["ready"]


@pytest.mark.parametrize("change,fragment", [
    ({"approved_bundle_sha256": "0" * 64}, "ZIP SHA-256"), ({"groups_sha256": "0" * 64}, "groups.csv"),
    ({"max_hours": 5}, "budget over"), ({"epochs": 500}, "budget over"), ({"commercial_use": True}, "commercial_use"),
    ({"qualification": True}, "not an exploratory"), ({"sources_admitted": ["mendeley_bolts"]}, "not named"),
])
def test_each_technical_fault_blocks(built, tmp_path, change, fragment):
    out, *_ = built
    receipt = signed(out, tmp_path, **change)
    report = pf.preflight(out / "bundle.zip", receipt)
    assert not report["ready"] and fragment in " ".join(report["blocking"])


def test_a_tampered_zip_a_test_split_and_a_forbidden_name_block(built, tmp_path):
    out, *_ = built
    receipt = signed(out, tmp_path)
    altered = tmp_path / "altered.zip"
    with zipfile.ZipFile(out / "bundle.zip") as old, zipfile.ZipFile(altered, "w") as new:
        for info in old.infolist():
            new.writestr(info.filename, old.read(info))
        new.writestr("test/images/extra.jpg", b"x")
    draft = json.loads(receipt.read_text())
    draft["approved_bundle_sha256"] = pf.sha256_file(altered)
    receipt.write_text(json.dumps(draft))
    report = pf.preflight(altered, receipt)
    text = " ".join(report["blocking"])
    assert not report["ready"] and "undeclared" in text and "test split" in text


def test_the_overlap_with_the_simulation_pack_is_reported_and_a_changed_notebook_blocks(built, tmp_path):
    out, _, sources, *_ = built
    pack = tmp_path / "pack"
    pack.mkdir()
    image = next((sources["mendeley_bolts"] / "images").iterdir())
    sha = pf.sha256_file(image)
    (pack / "simulation_pack.json").write_text(json.dumps({"simulation": True, "images": [
        {"file": "SIM-001.png", "original_sha256": sha, "sha256": "f" * 64}]}))
    report = pf.preflight(out / "bundle.zip", out / "qualification.draft.json", pack=pack)
    assert sum(report["info"]["simulation_overlap"]["same_bytes_in_bundle"].values()) == 1
    book = json.loads(te.NOTEBOOK.read_text(encoding="utf-8"))
    cell = next(c for c in book["cells"] if "".join(c["source"]).startswith("%%writefile /content/class_balance.py"))
    cell["source"] = ["%%writefile /content/class_balance.py\n", "x = 1\n"]
    changed = tmp_path / "nb.ipynb"
    changed.write_text(json.dumps(book))
    report = pf.preflight(out / "bundle.zip", out / "qualification.draft.json", notebook=changed)
    assert any("embedded class_balance" in b for b in report["blocking"])


def test_a_simulation_named_image_in_the_bundle_blocks(tmp_path):
    sources = {"mendeley_bolts": te.source(tmp_path / "m", ["SIM-001.png", "b.png"], 0),
               "mvtec_screws": te.source(tmp_path / "v", ["m1.png", "m2.png"], 10)}  # fmt: skip
    template = json.loads(te.TEMPLATE.read_text(encoding="utf-8"))
    rows = [{"image": f"{k}/{name}", "split": split} for k, name, split in (
        ("mendeley_bolts", "SIM-001.png", "train"), ("mendeley_bolts", "b.png", "valid"),
        ("mvtec_screws", "m1.png", "train"), ("mvtec_screws", "m2.png", "valid"))]
    groups = [{"image": r["image"], "group_id": f"g{i}"} for i, r in enumerate(rows)]
    te.be.build(sources, rows, groups, tmp_path / "out", template)
    report = pf.preflight(tmp_path / "out" / "bundle.zip", tmp_path / "out" / "qualification.draft.json")
    assert any("SIM-" in b for b in report["blocking"])
