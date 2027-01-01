"""The bundle builder enforces the evaluation-independence and licence policies and is reproducible."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location("assemble_yolo", Path(__file__).parents[1] / "tools" / "assemble_yolo.py")
ay = importlib.util.module_from_spec(SPEC)
sys.modules["assemble_yolo"] = ay
SPEC.loader.exec_module(ay)


def source(root, names):
    (root / "images").mkdir(parents=True)
    (root / "labels").mkdir()
    for index, name in enumerate(names):
        (root / "images" / name).write_bytes(b"img" + bytes([index]) + name.encode())
        (root / "labels" / (Path(name).stem + ".txt")).write_text(f"{index % 4} 0.5 0.5 0.1 0.1\n")
    return root


def fixture(tmp_path):
    return {
        "webcam": source(tmp_path / "wc", ["a.jpg", "b.jpg", "c.jpg"]),
        "mvtec": source(tmp_path / "mv", ["m1.png", "m2.png"]),
    }


ASSIGN = {"webcam/a.jpg": "train", "webcam/b.jpg": "valid", "webcam/c.jpg": "test", "mvtec/m1.png": "train",
          "mvtec/m2.png": "train"}  # fmt: skip


def test_bundle_layout_manifests_and_counts(tmp_path):
    out = tmp_path / "bundle"
    result = ay.assemble(fixture(tmp_path), ASSIGN, out, require_webcam_eval=True)
    assert result["images"] == 5 and result["per_source"]["mvtec"] == {"train": 2}
    assert (out / "train" / "images" / "mvtec__m1.png").is_file() and (
        out / "valid" / "labels" / "webcam__b.txt"
    ).is_file()
    assert "names: ['Bolt', 'Nut', 'Screw', 'Washer']" in (out / "data.yaml").read_text()
    manifest = json.loads((out / "bundle_manifest.json").read_text())
    assert all(len(f["sha256"]) == 64 for f in manifest["files"])
    assert "bundle_manifest.json" not in {f["path"] for f in manifest["files"]}
    assert sum(result["boxes_per_class"]["train"].values()) == 3


def test_external_images_in_evaluation_splits_are_refused(tmp_path):
    bad = {**ASSIGN, "mvtec/m2.png": "test"}
    with pytest.raises(ay.AssembleError, match="non-webcam images in valid or test"):
        ay.assemble(fixture(tmp_path), bad, tmp_path / "o", require_webcam_eval=True)


def test_forbidden_source_is_refused_even_when_assigned_to_train(tmp_path):
    with pytest.raises(ay.AssembleError, match="forbidden"):
        ay.assemble(fixture(tmp_path), ASSIGN, tmp_path / "o", forbid=("mvtec",))
    only_webcam = {k: v for k, v in ASSIGN.items() if k.startswith("webcam")}
    assert ay.assemble(fixture(tmp_path / "again"), only_webcam, tmp_path / "ok", forbid=("mvtec",))["images"] == 3


def test_unknown_missing_label_double_assignment_and_non_empty_output_are_refused(tmp_path):
    srcs = fixture(tmp_path)
    with pytest.raises(ay.AssembleError, match="do not exist"):
        ay.assemble(srcs, {**ASSIGN, "webcam/zzz.jpg": "train"}, tmp_path / "o1")
    (srcs["webcam"] / "labels" / "a.txt").unlink()
    with pytest.raises(ay.AssembleError, match="no label"):
        ay.assemble(srcs, ASSIGN, tmp_path / "o2")
    busy = tmp_path / "busy"
    busy.mkdir()
    (busy / "x").write_text("x")
    with pytest.raises(ay.AssembleError, match="not empty"):
        ay.assemble(fixture(tmp_path / "f"), ASSIGN, busy)
    csv_path = tmp_path / "a.csv"
    csv_path.write_text("image,split\na,train\na,test\n")
    with pytest.raises(ay.AssembleError, match="twice"):
        ay.read_assignments(csv_path)
    csv_path.write_text("image,split\na,holdout\n")
    with pytest.raises(ay.AssembleError, match="split must be"):
        ay.read_assignments(csv_path)


def test_zip_is_deterministic_for_the_same_bundle(tmp_path):
    out = tmp_path / "bundle"
    ay.assemble(fixture(tmp_path), ASSIGN, out)
    first = ay.make_zip(out, tmp_path / "one.zip")
    assert first == ay.make_zip(out, tmp_path / "two.zip")
    assert (tmp_path / "one.zip.sha256").read_text().startswith(first)


def test_groups_csv_is_written_with_bundle_paths_and_every_image_needs_a_group(tmp_path):
    groups = {k: f"g-{i}" for i, k in enumerate(ASSIGN)}
    out = tmp_path / "bundle"
    ay.assemble(fixture(tmp_path), ASSIGN, out, groups=groups)
    lines = (out / "groups.csv").read_text().splitlines()
    assert lines[0] == "image,source,split,group_id" and len(lines) == 6
    assert any(line.startswith("valid/images/webcam__b.jpg,webcam,valid,") for line in lines)
    del groups["webcam/a.jpg"]
    with pytest.raises(ay.AssembleError, match="no group"):
        ay.assemble(fixture(tmp_path / "x"), ASSIGN, tmp_path / "o2", groups=groups)


def test_quarantined_images_are_refused_even_when_assigned(tmp_path):
    with pytest.raises(ay.AssembleError, match="quarantined"):
        ay.assemble(fixture(tmp_path), ASSIGN, tmp_path / "b", quarantined={"mvtec": {"m2.png"}})
    assert not (tmp_path / "b" / "train" / "images" / "mvtec__m2.png").exists()


def test_a_built_bundle_verifies_and_every_tamper_is_detected(tmp_path):
    out = tmp_path / "bundle"
    ay.assemble(fixture(tmp_path), ASSIGN, out, require_webcam_eval=True)
    yaml = (out / "data.yaml").read_text()
    assert "train: train/images" in yaml and "val: valid/images" in yaml and "test: test/images" in yaml
    assert ay.verify_bundle(out) == {"images": 5, "files": 12, "verified": True}
    with pytest.raises(ay.AssembleError, match="quarantined"):
        ay.verify_bundle(out, {"mvtec": {"m1.png"}})
    (out / "data.yaml").write_text(yaml.replace("val: valid/images", "val: train/images"))
    with pytest.raises(ay.AssembleError, match="separate folders"):
        ay.verify_bundle(out)
    (out / "data.yaml").write_text(yaml)
    (out / "train" / "images" / "mvtec__m1.png").write_bytes(b"changed")
    with pytest.raises(ay.AssembleError, match="altered"):
        ay.verify_bundle(out)


def test_same_content_in_two_splits_is_detected(tmp_path):
    sources = fixture(tmp_path)
    (sources["mvtec"] / "images" / "m2.png").write_bytes((sources["mvtec"] / "images" / "m1.png").read_bytes())
    with pytest.raises(ay.AssembleError, match="appears in"):
        ay.assemble(sources, {**ASSIGN, "mvtec/m2.png": "valid"}, tmp_path / "b")


def built(tmp_path):
    out = tmp_path / "bundle"
    ay.assemble(fixture(tmp_path), ASSIGN, out, require_webcam_eval=True)
    return out


def rewrite_listing(out):
    """What a careful forger does: make the file listing agree with the tampered files."""
    files = [p for p in sorted(out.rglob("*")) if p.is_file() and p.name != "bundle_manifest.json"]
    listing = [{"path": p.relative_to(out).as_posix(), "size": p.stat().st_size, "sha256": ay.sha256(p)} for p in files]
    (out / "bundle_manifest.json").write_text(json.dumps({"files": listing}))


def test_an_undeclared_file_is_detected_even_in_a_hidden_place(tmp_path):
    out = built(tmp_path)
    (out / "train" / "images" / "extra.jpg").write_bytes(b"not declared")
    with pytest.raises(ay.AssembleError, match="undeclared file: train/images/extra.jpg"):
        ay.verify_bundle(out)
    (out / "train" / "images" / "extra.jpg").unlink()
    (out / "notes.txt").write_text("hello")
    with pytest.raises(ay.AssembleError, match="undeclared file: notes.txt"):
        ay.verify_bundle(out)
    rewrite_listing(out)  # listed now, but the builder never declared it
    with pytest.raises(ay.AssembleError, match="not in dataset_manifest"):
        ay.verify_bundle(out)


def test_an_altered_annotation_is_detected_even_after_the_listing_is_rewritten(tmp_path):
    out = built(tmp_path)
    label = out / "train" / "labels" / "webcam__a.txt"
    label.write_text("3 0.5 0.5 0.1 0.1\n")
    with pytest.raises(ay.AssembleError, match="altered file: train/labels/webcam__a.txt"):
        ay.verify_bundle(out)
    rewrite_listing(out)
    with pytest.raises(ay.AssembleError, match="annotation altered"):
        ay.verify_bundle(out)


@pytest.mark.parametrize("line", ["9 0.5 0.5 0.1 0.1", "0 1.5 0.5 0.1 0.1", "0 0.5 0.5 0.1", "0 a b c d"])
def test_a_malformed_annotation_is_reported(tmp_path, line):
    out = built(tmp_path)
    (out / "train" / "labels" / "webcam__a.txt").write_text(line + "\n")
    with pytest.raises(ay.AssembleError, match="invalid annotation"):
        ay.verify_bundle(out)


def test_a_quarantined_image_renamed_is_refused_by_content(tmp_path):
    sources = fixture(tmp_path)
    (sources["webcam"] / "images" / "renamed.jpg").write_bytes(b"quarantined content")
    (sources["webcam"] / "labels" / "renamed.txt").write_text("1 0.5 0.5 0.1 0.1\n")
    (tmp_path / "wc" / "quarantine" / "images").mkdir(parents=True)
    (tmp_path / "wc" / "quarantine" / "images" / "bad.jpg").write_bytes(b"quarantined content")
    with pytest.raises(ay.AssembleError, match="by name or content"):
        ay.assemble(sources, {**ASSIGN, "webcam/renamed.jpg": "train"}, tmp_path / "b1",
                    quarantined={"webcam": {"bad.jpg"}})  # fmt: skip


def test_renamed_quarantine_in_a_finished_bundle_and_missing_quarantine_source(tmp_path):
    sources = fixture(tmp_path)
    (tmp_path / "wc" / "quarantine" / "images").mkdir(parents=True)
    bad = b"img" + bytes([0]) + b"a.jpg"  # identical bytes to webcam/a.jpg
    (tmp_path / "wc" / "quarantine" / "images" / "q.jpg").write_bytes(bad)
    out = tmp_path / "bundle"
    with pytest.raises(ay.AssembleError, match="quarantined"):
        ay.assemble(sources, ASSIGN, out, quarantined={"webcam": {"q.jpg"}})
    with pytest.raises(ay.AssembleError, match="was not found"):
        ay.assemble(fixture(tmp_path / "y"), ASSIGN, tmp_path / "b2", quarantined={"webcam": {"ghost.jpg"}})
    clean = tmp_path / "clean"
    ay.assemble(sources, {k: v for k, v in ASSIGN.items() if k != "webcam/a.jpg"}, clean,
                quarantined={"webcam": {"q.jpg"}})  # fmt: skip
    assert json.loads((clean / "dataset_manifest.json").read_text())["quarantined_sha256"]
    (clean / "train" / "images" / "mvtec__m1.png").write_bytes(bad)
    data = json.loads((clean / "dataset_manifest.json").read_text())
    next(i for i in data["images"] if i["image"] == "mvtec/m1.png")["sha256"] = ay.sha256(
        clean / "train" / "images" / "mvtec__m1.png"
    )
    (clean / "dataset_manifest.json").write_text(json.dumps(data))
    rewrite_listing(clean)
    with pytest.raises(ay.AssembleError, match="under another name"):
        ay.verify_bundle(clean)
