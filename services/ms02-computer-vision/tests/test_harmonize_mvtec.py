"""Harmonisation keeps the originals, isolates the contested type and never rounds ambiguity into a class."""

import csv
import importlib.util
import json
import math
import sys
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "harmonize_mvtec", Path(__file__).parents[1] / "tools" / "harmonize_mvtec.py"
)
hm = importlib.util.module_from_spec(SPEC)
sys.modules["harmonize_mvtec"] = hm
SPEC.loader.exec_module(hm)


def source(tmp_path):
    root = tmp_path / "v1.1"
    (root / "images").mkdir(parents=True)
    cats = [{"id": i, "name": f"type_{i:03d}"} for i in range(1, 14)]
    images = [{"id": i, "file_name": f"s{i}.png", "width": 200, "height": 100} for i in (1, 2, 3)]
    for im in images:
        (root / "images" / im["file_name"]).write_bytes(b"png" + bytes([im["id"]]))
    ann = [
        {"id": 1, "image_id": 1, "category_id": 7, "bbox": [50, 100, 20, 20, 0.0]},  # nut
        {"id": 2, "image_id": 1, "category_id": 3, "bbox": [50, 50, 60, 10, math.pi / 2]},  # screw turned vertical
        {"id": 3, "image_id": 2, "category_id": 8, "bbox": [50, 100, 30, 10, 0.3]},  # contested
        {"id": 4, "image_id": 2, "category_id": 12, "bbox": [20, 20, 10, 5, 0.0]},  # screw
        {"id": 5, "image_id": 3, "category_id": 9, "bbox": [30, 30, 20, 20, 1.0]},  # nut, clean image
    ]
    (root / "mvtec_screws.json").write_text(json.dumps({"images": images, "categories": cats, "annotations": ann}))
    return root


def rows(path):
    return list(csv.DictReader(path.open(encoding="utf-8")))


def test_default_decision_isolates_the_contested_type_and_its_images(tmp_path):
    out = tmp_path / "out"
    report = hm.harmonise(source(tmp_path), out)
    assert report["ambiguous_boxes"] == 1 and report["quarantined_images"] == 1 and report["usable_images"] == 2
    assert report["boxes_per_class"] == {"Bolt": 0, "Nut": 2, "Screw": 2, "Washer": 0}
    assert [r["image"] for r in rows(out / "quarantine.csv")] == ["s2.png"]
    for kind in ("hbb", "obb"):
        assert not (out / kind / "images" / "s2.png").exists() and not (out / kind / "labels" / "s2.txt").exists()
        assert not (out / kind / "data.yaml").exists(), "no provisional yaml that validates on training images"
    assert (out / "quarantine" / "images" / "s2.png").is_file()


def test_original_oriented_annotations_are_preserved_exactly(tmp_path):
    out = tmp_path / "out"
    hm.harmonise(source(tmp_path), out)
    original = rows(out / "obb_original.csv")
    assert len(original) == 5
    first = next(r for r in original if r["type"] == "type_003")
    assert (float(first["row"]), float(first["col"]), float(first["width"]), float(first["height"])) == (50, 50, 60, 10)
    assert float(first["phi_rad"]) == pytest.approx(math.pi / 2)


def test_hbb_is_the_enclosing_box_and_obb_keeps_the_four_corners(tmp_path):
    out = tmp_path / "out"
    hm.harmonise(source(tmp_path), out)
    cls, cx, cy, w, h = (out / "hbb" / "labels" / "s1.txt").read_text().splitlines()[1].split()
    # a 60 x 10 box turned by 90 degrees at (row 50, col 50): 10 wide, 60 tall, clipped to the 100 px high image
    assert int(cls) == 2 and float(cx) == pytest.approx(50 / 200) and float(w) == pytest.approx(10 / 200)
    assert float(cy) == pytest.approx(0.5) and float(h) == pytest.approx(60 / 100)
    obb = (out / "obb" / "labels" / "s1.txt").read_text().splitlines()[1].split()
    assert int(obb[0]) == 2 and len(obb) == 9


def test_resolving_the_type_changes_labels_but_never_the_originals(tmp_path):
    root = source(tmp_path)
    for decision, expected in (
        ("screw", {"Bolt": 0, "Nut": 2, "Screw": 3, "Washer": 0}),
        ("bolt", {"Bolt": 1, "Nut": 2, "Screw": 2, "Washer": 0}),
        ("ignore", {"Bolt": 0, "Nut": 2, "Screw": 2, "Washer": 0}),
    ):
        out = tmp_path / decision
        report = hm.harmonise(root, out, decision)
        assert report["boxes_per_class"] == expected and report["quarantined_images"] == 0
        assert len(rows(out / "obb_original.csv")) == 5


def test_images_are_linked_not_altered_and_a_non_empty_output_is_refused(tmp_path):
    root = source(tmp_path)
    out = tmp_path / "out"
    hm.harmonise(root, out)
    assert (out / "hbb" / "images" / "s1.png").read_bytes() == (root / "images" / "s1.png").read_bytes()
    with pytest.raises(FileExistsError):
        hm.harmonise(root, out)
    with pytest.raises(ValueError):
        hm.harmonise(root, tmp_path / "x", "maybe")


def test_official_assignments_skip_the_quarantine_and_keep_each_image_in_one_split(tmp_path):
    root = source(tmp_path)
    for name, ids in (("train", [1, 2]), ("val", [3]), ("test", [])):
        doc = {"images": [{"id": i, "file_name": f"s{i}.png"} for i in ids]}
        (root / f"mvtec_screws_{name}.json").write_text(json.dumps(doc))
    out = tmp_path / "out"
    hm.harmonise(root, out)
    groups = tmp_path / "groups.csv"
    groups.write_text(
        "image,class,sha256,dhash,group_id,group_size,evidence\n"
        + "".join(f"s{i}.png,x,h{i},0,g{i},1,single\n" for i in (1, 2, 3))
    )
    result = hm.official_assignments(root, out, groups)
    assert result == {"assigned": 2, "per_split": {"train": 1, "valid": 1}, "quarantined": 1}
    assert [r["image"] for r in rows(out / "assignments_official.csv")] == ["s1.png", "s3.png"]
    usable = rows(out / "groups_usable.csv")
    assert [r["image"] for r in usable] == ["s1.png", "s3.png"]
    assert {r["class"] for r in usable} <= {"bolt", "nut", "screw", "washer", "empty"}, "a class, not a file-name guess"
