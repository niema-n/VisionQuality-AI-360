"""The exploratory bundle admits only allowed sources, has no test split, and its notebook gate stops bad receipts."""

import importlib.util
import json
import struct
import sys
import types
import zipfile
import zlib
from pathlib import Path

import pytest

TOOLS = Path(__file__).parents[1] / "tools"
REPO = Path(__file__).parents[3]
NOTEBOOK = REPO / "evidence" / "ms02-l15c" / "colab_yolo_exploratory.ipynb"
TEMPLATE = REPO / "evidence" / "ms02-l15c" / "qualification-yolo-exploratory.template.json"
pytestmark = pytest.mark.skipif(
    not (NOTEBOOK.exists() and TEMPLATE.exists()),
    reason="L15C evidence (notebook and qualification template) is not part of the delivery snapshot",
)


def load(name):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


be, cr, ay = load("build_exploratory"), load("colab_receipt"), load("assemble_yolo")


def png(path, seed):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    raw = (b"\x00" + bytes((seed + x) % 256 for x in range(32)) * 3) * 32
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 32, 32, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))  # fmt: skip


def source(root, names, offset):
    (root / "images").mkdir(parents=True)
    (root / "labels").mkdir()
    for index, name in enumerate(names):
        png(root / "images" / name, offset + index)
        (root / "labels" / (Path(name).stem + ".txt")).write_text(f"{(index + offset) % 4} 0.5 0.5 0.2 0.2\n")
    return root


ASSIGN = [("mendeley_bolts/a.png", "train"), ("mendeley_bolts/b.png", "valid"), ("mendeley_bolts/c.png", "test"),
          ("mvtec_screws/m1.png", "train"), ("mvtec_screws/m2.png", "valid")]  # fmt: skip
GROUPS = [{"image": k, "group_id": f"g{i}"} for i, (k, _) in enumerate(ASSIGN)]


@pytest.fixture
def built(tmp_path):
    sources = {"mendeley_bolts": source(tmp_path / "m", ["a.png", "b.png", "c.png"], 0),
               "mvtec_screws": source(tmp_path / "v", ["m1.png", "m2.png"], 10)}  # fmt: skip
    template = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    rows = [{"image": k, "split": s} for k, s in ASSIGN]
    summary = be.build(sources, rows, GROUPS, tmp_path / "out", template)
    return tmp_path / "out", summary, sources, rows, template


def test_test_rows_are_dropped_and_the_bundle_has_train_and_valid_only(built):
    out, summary, *_ = built
    assert summary["test_rows_dropped"] == 1 and summary["images"] == 4
    assert not (out / "bundle" / "test").exists()
    assert set(summary["per_source"]["mendeley_bolts"]) == {"train", "valid"}
    ay.verify_bundle(out / "bundle")


def test_the_receipt_draft_binds_facts_and_signs_nothing(built):
    out, *_ = built
    receipt = json.loads((out / "qualification.draft.json").read_text(encoding="utf-8"))
    assert receipt["decision"] == "NO-GO" and receipt["qualification"] is False and receipt["stage"] == "exploratory"
    assert receipt["sources_admitted"] == ["mendeley_bolts", "mvtec_screws"]
    assert receipt["non_commercial_sources"] == ["mvtec_screws"] and receipt["commercial_use"] is False
    assert all(str(receipt[g]).startswith("PENDING") for g in cr.EXPLORATORY_GATES if g != "decision")
    assert receipt["approved_bundle_sha256"] and receipt["groups_sha256"]


@pytest.mark.parametrize(
    "key", ["zenodo_mechanical_parts", "roboflow_fastener_object_detection", "arg_fixings_3", "nope"]
)
def test_sources_that_are_no_go_on_hold_or_unknown_are_refused_before_anything_is_copied(tmp_path, key):
    sources = {key: source(tmp_path / "s", ["a.png"], 0)}
    template = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    with pytest.raises(be.ExploratoryError, match="not admissible"):
        be.build(sources, [{"image": f"{key}/a.png", "split": "train"}], [], tmp_path / "out", template)
    assert not (tmp_path / "out").exists()


def test_a_bundle_with_a_test_split_cannot_get_an_exploratory_receipt(built, tmp_path):
    _, _, sources, rows, template = built
    plain = tmp_path / "plain"
    ay.assemble(sources, {k: s for k, s in ASSIGN}, plain, groups={k: f"g{i}" for i, (k, _) in enumerate(ASSIGN)})
    archive = tmp_path / "plain.zip"
    ay.make_zip(plain, archive)
    with pytest.raises(ValueError, match="test split stays closed"):
        cr.draft_exploratory(archive, tmp_path / "x.csv", template, be.ms.load_sources())


def cells():
    book = json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"]
    return ["".join(c["source"]) for c in book if c["cell_type"] == "code"]


def run(tmp_path, receipt, archive, monkeypatch):
    path = tmp_path / "qualification.json"
    path.write_text(json.dumps(receipt))
    stub = types.ModuleType("google.colab")
    stub.files = types.SimpleNamespace(upload=lambda: {str(archive): archive.read_bytes()})
    monkeypatch.setitem(sys.modules, "google", types.ModuleType("google"))
    monkeypatch.setitem(sys.modules, "google.colab", stub)
    namespace = {}
    gate = cells()[0].replace("/content/qualification.json", path.as_posix())
    upload = cells()[1].replace("/content/bundle", (tmp_path / "content").as_posix())
    exec(compile(gate, "gate", "exec"), namespace)  # noqa: S102
    exec(compile(upload, "upload", "exec"), namespace)  # noqa: S102
    return namespace


def signed(receipt):
    return receipt | {g: "GO" for g in cr.EXPLORATORY_GATES} | {"bolt_screw_spot_check": "GO"}


def test_an_unsigned_draft_stops_and_a_signed_one_passes_the_real_cells(built, tmp_path, monkeypatch):
    out, *_ = built
    draft = json.loads((out / "qualification.draft.json").read_text(encoding="utf-8"))
    (tmp_path / "a").mkdir()
    with pytest.raises(RuntimeError, match="gates not passed"):
        run(tmp_path / "a", draft, out / "bundle.zip", monkeypatch)
    (tmp_path / "b").mkdir()
    namespace = run(tmp_path / "b", signed(draft), out / "bundle.zip", monkeypatch)
    assert len(namespace["GROUPS"]) == 4


def test_budget_sources_test_split_and_tampering_are_each_stopped(built, tmp_path, monkeypatch):
    out, *_ = built
    draft = signed(json.loads((out / "qualification.draft.json").read_text(encoding="utf-8")))
    for number, change, match in ((1, {"max_hours": 6}, "budget"), (2, {"qualification": True}, "not a qualification"),
                                  (3, {"commercial_use": True}, "non-commercial"),
                                  (4, {"sources_admitted": ["mendeley_bolts"]}, "not admitted")):  # fmt: skip
        folder = tmp_path / f"c{number}"
        folder.mkdir()
        with pytest.raises((RuntimeError, AssertionError), match=match):
            run(folder, draft | change, out / "bundle.zip", monkeypatch)
    extra = tmp_path / "extra.zip"
    with zipfile.ZipFile(out / "bundle.zip") as old, zipfile.ZipFile(extra, "w") as new:
        for info in old.infolist():
            new.writestr(info.filename, old.read(info))
        new.writestr("train/images/undeclared.jpg", b"x")
    folder = tmp_path / "c5"
    folder.mkdir()
    receipt = draft | {"approved_bundle_sha256": cr.digest(extra.read_bytes())}
    with pytest.raises(RuntimeError, match="undeclared"):
        run(folder, receipt, extra, monkeypatch)


def test_the_notebook_is_unexecuted_embeds_the_tested_modules_and_never_touches_test_or_export():
    book = json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"]
    assert all(not c.get("outputs") and c.get("execution_count") is None for c in book if c["cell_type"] == "code")
    sources = cells()
    for name in ("yolo_eval", "class_balance"):
        embedded = next(s for s in sources if s.startswith(f"%%writefile /content/{name}.py"))
        assert embedded.split("\n", 1)[1].strip() == (TOOLS / f"{name}.py").read_text(encoding="utf-8").strip()
    text = "\n".join(sources)
    assert "test/images" not in text and "files.download" not in text and "export(" not in text
    assert "EXPLORATORY, NOT A QUALIFICATION RESULT" in text
    template = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    assert template["decision"] == "NO-GO" and template["qualification"] is False and template["max_hours"] <= 2
