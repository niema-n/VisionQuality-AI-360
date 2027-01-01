"""Harmonising a Roboflow-style source: mapping, quarantine, annotation checks and provenance groups."""

import csv
import importlib.util
import json
import struct
import sys
import zlib
from pathlib import Path

import pytest

TOOLS = Path(__file__).parents[1] / "tools"


def load(name):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


hs = load("harmonize_source")


def png(path, size=64, seed=0):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    raw = (b"\x00" + bytes((seed + x) % 256 for x in range(size)) * 3) * size
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))  # fmt: skip


SOURCE = {"name": "test source", "license": "CC BY 4.0", "format": "yolo",
          "class_mapping": {"bolt": "Bolt", "nut": "Nut", "mystery": "AMBIGUOUS", "gear": None},
          "exclude_images_with_classes": ["gear"]}  # fmt: skip


def dataset(root, rows):
    (root / "train" / "images").mkdir(parents=True)
    (root / "train" / "labels").mkdir()
    (root / "data.yaml").write_text("nc: 4\nnames: ['bolt', 'nut', 'mystery', 'gear']\n")
    for index, (name, label) in enumerate(rows.items()):
        png(root / "train" / "images" / name, seed=index)
        if label is not None:
            (root / "train" / "labels" / (Path(name).stem + ".txt")).write_text(label)
    return root


GOOD = "0 0.5 0.5 0.2 0.2\n1 0.2 0.2 0.1 0.1\n"
ROWS = {
    "good_jpg.rf.aaa.png": GOOD,
    "good_jpg.rf.bbb.png": GOOD,
    "gear_jpg.rf.ccc.png": "3 0.5 0.5 0.2 0.2\n0 0.2 0.2 0.1 0.1\n",
    "mystery_jpg.rf.ddd.png": "2 0.5 0.5 0.2 0.2\n",
    "empty_jpg.rf.eee.png": "",
    "nolabel_jpg.rf.fff.png": None,
    "bad_jpg.rf.ggg.png": "0 0.5 0.5 0 0.2\n0 0.5 0.5 0.2 0.2\n0 0.5 0.5 0.2 0.2\n"
                          "1 0.95 0.5 0.2 0.1\n0 0.1 0.1 0.01 0.01\n",
    "clash_jpg.rf.hhh.png": "0 0.5 0.5 0.2 0.2\n1 0.5 0.5 0.2 0.2\n",
}


def read(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


@pytest.fixture
def result(tmp_path):
    out = tmp_path / "out"
    report = hs.harmonise(SOURCE, dataset(tmp_path / "src", ROWS), out)
    return out, report


def test_usable_images_are_labelled_with_the_four_classes_and_the_source_is_untouched(result, tmp_path):
    out, report = result
    assert sorted(p.name for p in (out / "images").iterdir()) == ["bad_jpg.rf.ggg.png", "good_jpg.rf.aaa.png",
                                                                  "good_jpg.rf.bbb.png"]  # fmt: skip
    assert (out / "labels" / "good_jpg.rf.aaa.txt").read_text().splitlines()[0].startswith("0 ")
    assert report["boxes_per_class"]["Bolt"] >= 3 and report["boxes_per_class"]["Screw"] == 0
    assert len(list((tmp_path / "src" / "train" / "images").iterdir())) == 8


def test_quarantine_has_one_reason_per_image_and_keeps_the_files(result):
    out, _ = result
    reasons = {r["image"]: r["reason"] for r in read(out / "quarantine.csv")}
    assert reasons["gear_jpg.rf.ccc.png"].startswith("excluded class")
    assert reasons["mystery_jpg.rf.ddd.png"].startswith("ambiguous class")
    assert reasons["empty_jpg.rf.eee.png"].startswith("no usable box")
    assert reasons["nolabel_jpg.rf.fff.png"].startswith("no usable box")
    assert reasons["clash_jpg.rf.hhh.png"].startswith("conflicting classes")
    assert all((out / "quarantine" / "images" / name).is_file() for name in reasons)
    assert not any((out / "images" / name).exists() for name in reasons)


def test_annotation_problems_are_listed_without_losing_the_good_boxes(result):
    out, report = result
    issues = {(r["image"], r["issue"]) for r in read(out / "annotation_issues.csv")}
    assert ("nolabel_jpg.rf.fff.png", "missing label file") in issues
    assert ("bad_jpg.rf.ggg.png", "non-positive box") in issues
    assert ("bad_jpg.rf.ggg.png", "duplicate box (same class, IoU > 0.9)") in issues
    assert ("bad_jpg.rf.ggg.png", "box outside the image, clipped") in issues
    assert ("bad_jpg.rf.ggg.png", "tiny box (< 4 px)") in issues
    assert len((out / "labels" / "bad_jpg.rf.ggg.txt").read_text().splitlines()) == 3
    assert report["ambiguous_boxes"] == 1 and read(out / "ambiguous_boxes.csv")[0]["class"] == "mystery"


def test_roboflow_copies_share_a_provenance_group_and_an_existing_output_is_refused(result, tmp_path):
    out, report = result
    groups = {r["image"]: r["source_group"] for r in read(out / "provenance.csv")}
    assert groups["good_jpg.rf.aaa.png"] == groups["good_jpg.rf.bbb.png"] == "good_jpg"
    assert report["photo_groups"] == 7
    with pytest.raises(FileExistsError):
        hs.harmonise(SOURCE, tmp_path / "src", out)


def test_the_real_mapping_of_the_four_new_sources_blocks_ambiguous_and_excluded_classes():
    ms = load("merge_sources")
    sources = ms.load_sources()
    assert ms.map_class(sources["roboflow_fastener_object_detection"], "undefined") == "AMBIGUOUS"
    assert ms.map_class(sources["zenodo_mechanical_parts"], "Bolt") == "AMBIGUOUS"
    assert ms.map_class(sources["zenodo_mechanical_parts"], "Gear") is None
    assert ms.map_class(sources["roboflow_mechanical_fasteners"], "washer") == "Washer"
    assert ms.map_class(sources["mendeley_bolts"], "Bolt") == "Bolt"
    statuses = {s["decision"]["status"] for s in sources.values()}
    assert statuses == {"GO", "GO_CONDITIONAL", "GO_ACADEMIC", "NO_GO", "HOLD"}


def test_coco_splits_reader_gives_normalised_boxes(tmp_path):
    ms = load("merge_sources")
    folder = tmp_path / "train"
    folder.mkdir()
    png(folder / "a.png", size=100)
    (folder / "_annotations.coco.json").write_text(json.dumps({
        "categories": [{"id": 0, "name": "Nut"}],
        "images": [{"id": 1, "file_name": "a.png", "width": 100, "height": 100}],
        "annotations": [{"image_id": 1, "category_id": 0, "bbox": [10, 20, 30, 40]}]}))  # fmt: skip
    [(image, split, boxes, _)] = list(ms.coco_split_items(tmp_path))
    assert (image.name, split) == ("a.png", "train") and boxes[0] == ("Nut", 0.25, 0.4, 0.3, 0.4)
