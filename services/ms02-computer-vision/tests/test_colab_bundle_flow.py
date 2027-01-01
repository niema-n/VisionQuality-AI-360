"""End to end, without Colab or training: bundle -> draft receipt -> the notebook's own gate and upload cells."""

import importlib.util
import json
import shutil
import sys
import types
import zipfile
from pathlib import Path

import pytest

TOOLS = Path(__file__).parents[1] / "tools"
REPO = Path(__file__).parents[3]
NOTEBOOK = REPO / "evidence" / "ms02-l15c" / "colab_yolo_fasteners.ipynb"
TEMPLATE = REPO / "evidence" / "ms02-l15c" / "qualification-yolo-fasteners.template.json"
pytestmark = pytest.mark.skipif(not NOTEBOOK.exists(), reason="notebook not present in this checkout")


def load(name):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


ay, cr = load("assemble_yolo"), load("colab_receipt")
SOURCES = json.loads((TOOLS / "external_sources.json").read_text(encoding="utf-8"))["sources"]


def source(root, names, offset=0):
    (root / "images").mkdir(parents=True)
    (root / "labels").mkdir()
    for index, name in enumerate(names):
        (root / "images" / name).write_bytes(b"img" + bytes([index + offset]) + name.encode())
        (root / "labels" / (Path(name).stem + ".txt")).write_text(f"{index % 4} 0.5 0.5 0.1 0.1\n")
    return root


def build(tmp_path, *, valid_from="webcam", shared_group=False):
    sources = {"webcam": source(tmp_path / "wc", ["a.jpg", "b.jpg", "c.jpg"]),
               "mvtec": source(tmp_path / "mv", ["m1.png", "m2.png"], 10)}  # fmt: skip
    assign = {"webcam/a.jpg": "train", "webcam/b.jpg": "valid", "webcam/c.jpg": "test", "mvtec/m1.png": "train",
              "mvtec/m2.png": "train"}  # fmt: skip
    if valid_from == "mvtec":
        assign["mvtec/m2.png"] = "valid"
    groups = {k: f"g-{k}" for k in assign}
    if shared_group:
        groups["webcam/b.jpg"] = groups["webcam/a.jpg"]
    assignments = tmp_path / "assignments.csv"
    assignments.write_text("image,split\n" + "".join(f"{k},{v}\n" for k, v in assign.items()))
    out = tmp_path / "bundle"
    ay.assemble(sources, assign, out, groups=groups)
    archive = out.with_suffix(".zip")
    ay.make_zip(out, archive)
    return archive, assignments


def signed(draft):
    """What a person's written sign-off would change: only the gates, the thresholds and the test lock."""
    go = {k: "GO" for k in cr.GATES} | {"stage": "external_plus_webcam"}
    go["thresholds"] = {"min_recall_per_class": 0.8, "min_precision_per_class": 0.8, "max_latency_ms_p95": 100}
    return draft | go


def cells():
    book = json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"]
    return ["".join(c["source"]) for c in book if c["cell_type"] == "code"]


def run_notebook(tmp_path, receipt, archive, monkeypatch):
    receipt_path = tmp_path / "qualification.json"
    receipt_path.write_text(json.dumps(receipt))
    stub = types.ModuleType("google.colab")
    stub.files = types.SimpleNamespace(upload=lambda: {str(archive): archive.read_bytes()})
    monkeypatch.setitem(sys.modules, "google", types.ModuleType("google"))
    monkeypatch.setitem(sys.modules, "google.colab", stub)
    namespace = {}
    gate, upload = cells()[0], cells()[1]
    gate = gate.replace("/content/qualification.json", receipt_path.as_posix())
    upload = upload.replace("/content/bundle", (tmp_path / "content").as_posix())
    exec(compile(gate, "gate", "exec"), namespace)  # noqa: S102
    exec(compile(upload, "upload", "exec"), namespace)  # noqa: S102
    return namespace


def draft_for(archive, assignments):
    return cr.draft(archive, assignments, json.loads(TEMPLATE.read_text(encoding="utf-8")), SOURCES)


def test_draft_binds_digests_and_facts_but_signs_nothing(tmp_path):
    archive, assignments = build(tmp_path)
    receipt = draft_for(archive, assignments)
    assert receipt["decision"] == "NO-GO" and all(str(receipt[g]).startswith(("PENDING", "NO-GO")) for g in cr.GATES)
    assert receipt["webcam_eval_only"] is True and receipt["commercial_use"] is False
    assert receipt["non_commercial_sources"] == ["mvtec_screws"]
    assert receipt["bundle_facts"]["webcam_groups_in_valid_and_test"] == 2
    assert receipt["test_evaluation_approved"] is False and receipt["frozen_sha256"] is None


def test_an_unsigned_draft_stops_at_the_gate(tmp_path, monkeypatch):
    archive, assignments = build(tmp_path)
    with pytest.raises(RuntimeError, match="gates not passed"):
        run_notebook(tmp_path, draft_for(archive, assignments), archive, monkeypatch)


def test_a_signed_receipt_passes_the_real_gate_and_upload_cells(tmp_path, monkeypatch):
    archive, assignments = build(tmp_path)
    namespace = run_notebook(tmp_path, signed(draft_for(archive, assignments)), archive, monkeypatch)
    assert len(namespace["GROUPS"]) == 5 and (tmp_path / "content" / "data.yaml").is_file()


def test_a_non_webcam_image_in_valid_is_reported_by_the_draft_and_stopped_by_the_notebook(tmp_path, monkeypatch):
    archive, assignments = build(tmp_path, valid_from="mvtec")
    receipt = draft_for(archive, assignments)
    assert receipt["webcam_eval_only"] is False
    with pytest.raises(AssertionError, match="webcam"):
        run_notebook(tmp_path, signed(receipt), archive, monkeypatch)


def test_a_group_crossing_two_splits_is_stopped_by_the_notebook(tmp_path, monkeypatch):
    archive, assignments = build(tmp_path, shared_group=True)
    with pytest.raises(RuntimeError, match="groups cross splits"):
        run_notebook(tmp_path, signed(draft_for(archive, assignments)), archive, monkeypatch)


def test_an_altered_file_or_zip_is_stopped_by_the_notebook(tmp_path, monkeypatch):
    archive, assignments = build(tmp_path)
    receipt = signed(draft_for(archive, assignments))
    altered = tmp_path / "altered.zip"
    with zipfile.ZipFile(archive) as source_zip, zipfile.ZipFile(altered, "w") as target:
        for info in source_zip.infolist():
            data = source_zip.read(info)
            target.writestr(info.filename, b"tampered" if info.filename.endswith("webcam__a.jpg") else data)
    with pytest.raises(RuntimeError, match="digest differs"):
        run_notebook(tmp_path, receipt, altered, monkeypatch)
    rebound = receipt | {"approved_bundle_sha256": cr.digest(altered.read_bytes())}
    shutil.rmtree(tmp_path / "content", ignore_errors=True)
    with pytest.raises(RuntimeError, match="File mismatch"):
        run_notebook(tmp_path, rebound, altered, monkeypatch)
