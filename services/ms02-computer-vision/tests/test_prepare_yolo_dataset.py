"""Tests for the gated, group-disjoint CSV to YOLO preparation utility."""

import csv
import json
import runpy
import subprocess
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "services/ms02-computer-vision/tools/prepare_yolo_dataset.py"
CLASSES = ("screw", "nut", "bolt", "washer")


def make_inputs(root: Path, groups: int = 60) -> tuple[Path, Path]:
    source = root / "source"
    source.mkdir()
    annotations = root / "boxes.csv"
    rows = []
    for group in range(groups):
        for class_name in CLASSES:
            name = f"part-{group:03d}-{class_name}.png"
            Image.new("RGB", (100, 80), (group, 40, 80)).save(source / name)
            rows.append({"image_path": name, "class": class_name, "xmin": "10", "ymin": "10",
                         "xmax": "50", "ymax": "60", "group_id": f"lot-a-part-{group:03d}"})
    background = "empty.png"
    Image.new("RGB", (100, 80), "white").save(source / background)
    rows.append({"image_path": background, "class": "background", "xmin": "", "ymin": "",
                 "xmax": "", "ymax": "", "group_id": "lot-a-part-empty"})
    with annotations.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=("image_path", "class", "xmin", "ymin", "xmax", "ymax", "group_id"))
        writer.writeheader()
        writer.writerows(rows)
    receipt = root / "qualification.json"
    receipt.write_text(json.dumps({"dataset_qualified": True, "dataset_version": "fixture-v1"}), encoding="utf-8")
    return source, annotations


def run(source: Path, annotations: Path, output: Path, receipt: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), "--source-root", str(source), "--annotations", str(annotations),
                           "--output", str(output), "--qualification-receipt", str(receipt)],
                          capture_output=True, text=True, check=False)


def test_converts_boxes_and_keeps_groups_disjoint(tmp_path: Path) -> None:
    source, annotations = make_inputs(tmp_path)
    output = tmp_path / "prepared"
    result = run(source, annotations, output, tmp_path / "qualification.json")

    assert result.returncode == 0, result.stderr
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assignments = {row["group_id"]: row["split"] for row in manifest["rows"]}
    assert set(assignments.values()) == {"train", "val", "test"}
    assert (output / "labels/train").is_dir()
    assert (output / "labels/val").is_dir()
    assert (output / "labels/test").is_dir()
    assert all(manifest["split_box_counts"][f"{split}/{class_name}"] > 0
               for split in ("train", "val", "test") for class_name in CLASSES)
    empty = next(row for row in manifest["rows"] if row["source_path"] == "empty.png")
    assert empty["boxes"] == 0
    label = output / "labels" / empty["split"] / f"{empty['image_id']}.txt"
    assert label.read_text(encoding="utf-8") == ""


def test_requires_qualified_dataset_receipt(tmp_path: Path) -> None:
    source, annotations = make_inputs(tmp_path)
    receipt = tmp_path / "qualification.json"
    receipt.write_text(json.dumps({"dataset_qualified": False}), encoding="utf-8")
    result = run(source, annotations, tmp_path / "prepared", receipt)

    assert result.returncode != 0
    assert "qualification receipt" in result.stderr


def test_rejects_parent_path_escape(tmp_path: Path) -> None:
    source, annotations = make_inputs(tmp_path)
    with annotations.open("a", newline="", encoding="utf-8") as stream:
        csv.writer(stream).writerow(("../outside.png", "screw", 1, 1, 10, 10, "outside"))
    result = run(source, annotations, tmp_path / "prepared", tmp_path / "qualification.json")

    assert result.returncode != 0
    assert "safe relative path" in result.stderr


def test_rejects_exact_duplicate_images_across_groups_and_splits(tmp_path: Path) -> None:
    source, annotations = make_inputs(tmp_path)
    group_split = runpy.run_path(str(SCRIPT))["group_split"]
    groups = {}
    for index in range(1000):
        group_id = f"duplicate-{index}"
        groups.setdefault(group_split(group_id, 42), group_id)
        if len(groups) == 3:
            break
    source_image = next(source.glob("part-000-screw.png"))
    duplicate_bytes = source_image.read_bytes()
    rows = []
    for group_id in groups.values():
        name = f"{group_id}.png"
        (source / name).write_bytes(duplicate_bytes)
        rows.append({"image_path": name, "class": "screw", "xmin": "10", "ymin": "10",
                     "xmax": "50", "ymax": "60", "group_id": group_id})
    with annotations.open("a", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=("image_path", "class", "xmin", "ymin", "xmax", "ymax", "group_id"))
        writer.writerows(rows)

    # Confirm that the fixture groups really span separate partitions for this locked seed.
    assert {group_split(group_id, 42) for group_id in groups.values()} == {"train", "val", "test"}
    result = run(source, annotations, tmp_path / "prepared", tmp_path / "qualification.json")

    assert result.returncode != 0
    assert "exact duplicate image hashes cross partitions" in result.stderr
