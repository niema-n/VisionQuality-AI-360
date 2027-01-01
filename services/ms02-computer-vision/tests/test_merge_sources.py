"""Taxonomy mapping, source inventories and the independence rule of the partition."""

import importlib.util
import json
import math
import struct
import sys
import zlib
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location("merge_sources", Path(__file__).parents[1] / "tools" / "merge_sources.py")
ms = importlib.util.module_from_spec(SPEC)
sys.modules["merge_sources"] = ms
SPEC.loader.exec_module(ms)


def png(path, width=64, height=48):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    raw = (b"\x00" + b"\x80" * (width * 3)) * height
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))  # fmt: skip


def yolo_source(root, names, images):
    """images: (split, stem, [label lines])."""
    (root).mkdir(parents=True, exist_ok=True)
    (root / "data.yaml").write_text("train: train/images\nnames: " + str(names) + "\n")
    for split, stem, lines in images:
        png(root / split / "images" / f"{stem}.png")
        (root / split / "labels").mkdir(parents=True, exist_ok=True)
        (root / split / "labels" / f"{stem}.txt").write_text("\n".join(lines))


def test_the_shipped_definitions_cover_six_sources_and_only_canonical_targets():
    sources = ms.load_sources()
    assert len(sources) == 6
    for source in sources.values():
        targets = {t for t in source["class_mapping"].values() if t not in (None, "TO_CONFIRM", "AMBIGUOUS")}
        assert targets <= set(ms.CANON)
        assert source["license"] and source["page"] and source["citation"]
    mvtec = sources["mvtec_screws"]["class_mapping"]
    assert "Washer" not in mvtec.values(), "MVTec Screws has no washer class"
    assert "Bolt" not in mvtec.values(), "MVTec Screws v1.1 has no unambiguous bolt"
    assert sources["mvtec_screws"]["commercial_use"] is False
    assert sources["roboflow_fastener_object_detection"]["class_mapping"]["undefined"] == "AMBIGUOUS"
    zenodo = sources["zenodo_mechanical_parts"]
    assert zenodo["format"] == "coco_splits" and zenodo["commercial_use"] is False


def test_oriented_box_becomes_the_enclosing_axis_aligned_box():
    assert ms.obb_to_hbb(100, 50, 40, 10, 0) == (100, 50, 40, 10)
    cx, cy, w, h = ms.obb_to_hbb(100, 50, 40, 10, math.pi / 2)
    assert (round(w, 6), round(h, 6)) == (10, 40)
    _, _, w45, h45 = ms.obb_to_hbb(0, 0, 40, 10, math.pi / 4)
    assert w45 == pytest.approx(h45) and w45 == pytest.approx(50 / math.sqrt(2))


def test_yolo_inventory_counts_classes_polygons_and_flags_unmapped_names(tmp_path):
    root = tmp_path / "src"
    yolo_source(root, ["bolt", "nut", "rivet"], [("train", "a", ["0 0.5 0.5 0.2 0.2", "1 0.3 0.3 0.1 0.1"]),
                                                   ("valid", "b", ["2 0.5 0.5 0.2 0.2"]),
                                                   ("train", "c", ["0 0.1 0.1 0.3 0.1 0.3 0.3 0.1 0.3"])])  # fmt: skip
    source = ms.load_sources()["mendeley_bolts"]
    report = ms.inventory(source, root)
    assert report["images"] == 3 and report["polygon_rows"] == 1
    assert report["classes"] == {"bolt": 2, "nut": 1, "rivet": 1}
    assert not report["ok"] and any("rivet" in p for p in report["problems"])
    assert report["short_side_px"] == {"min": 48, "max": 48}


def test_plan_excludes_images_with_ignored_classes_rather_than_relabelling(tmp_path):
    root = tmp_path / "zen"
    yolo_source(root, ["bearing", "bolt", "gear", "nut"], [("train", "a", ["1 0.5 0.5 0.2 0.2"]),
                                                          ("train", "b", ["1 0.5 0.5 0.2 0.2", "0 0.2 0.2 0.1 0.1"]),
                                                          ("train", "c", ["3 0.5 0.5 0.2 0.2"])])  # fmt: skip
    source = {**ms.load_sources()["zenodo_mechanical_parts"], "format": "yolo"}
    result = ms.plan(source, root)
    assert result["images"] == {"kept_with_boxes": 2, "excluded_image": 1}
    assert result["kept_boxes_per_class"] == {"Bolt": 0, "Nut": 1, "Screw": 0, "Washer": 0}, "bolt is AMBIGUOUS"


def test_to_confirm_class_blocks_the_plan(tmp_path):
    root = tmp_path / "rf"
    yolo_source(root, ["hex-washer"], [("train", "a", ["0 0.5 0.5 0.2 0.2"])])
    with pytest.raises(ms.MergeError, match="TO_CONFIRM"):
        source = {**ms.load_sources()["roboflow_mechanical_fasteners"], "class_mapping": {"hex-washer": "TO_CONFIRM"}}
        ms.plan(source, root)


def test_mvtec_v11_oriented_boxes_use_row_first_and_map_type_names(tmp_path):
    root = tmp_path / "mv"
    png(root / "images" / "screws_001.png", 200, 100)
    # row 30, col 120: a 40 x 10 box turned by 90 degrees becomes 10 wide and 40 tall, centred at x=120, y=30
    doc = {"images": [{"id": 1, "file_name": "screws_001.png", "width": 200, "height": 100}],
           "categories": [{"id": 7, "name": "type_007"}, {"id": 12, "name": "type_012"}],
           "annotations": [{"id": 1, "image_id": 1, "category_id": 12, "bbox": [30, 120, 40, 10, math.pi / 2]},
                           {"id": 2, "image_id": 1, "category_id": 7, "bbox": [50, 20, 10, 10, 0]}]}  # fmt: skip
    (root / "mvtec_screws.json").write_text(json.dumps(doc))
    source = ms.load_sources()["mvtec_screws"]
    assert ms.plan(source, root)["kept_boxes_per_class"] == {"Bolt": 0, "Nut": 1, "Screw": 1, "Washer": 0}
    boxes = next(iter(ms.items_for(source, root)))[2]
    assert boxes[0][0] == "type_012" and boxes[0][1:] == pytest.approx((120 / 200, 30 / 100, 10 / 200, 40 / 100))
    assert boxes[1][1:] == pytest.approx((20 / 200, 50 / 100, 10 / 200, 10 / 100))


def test_mvtec_v11_mapping_covers_exactly_the_thirteen_types_and_flags_the_contested_one():
    source = ms.load_sources()["mvtec_screws"]
    assert set(source["class_mapping"]) == {f"type_{i:03d}" for i in range(1, 14)}
    assert {k for k, v in source["class_mapping"].items() if v == "Nut"} == {
        "type_007",
        "type_009",
        "type_010",
        "type_011",
    }
    assert "DECIDED Screw" in source["taxonomy_notes"]["type_008"] and source["expected"]["boxes"] == 4427
    assert source["class_mapping"]["type_008"] == "Screw", "the visual decision is recorded in the mapping itself"


def groups_for(rows):
    return [{"image": i, "class": c, "sha256": i, "dhash": "0", "group_id": g, "group_size": 1, "evidence": "x"}
            for i, c, g in rows]  # fmt: skip


def test_external_images_are_train_only_and_duplicates_of_webcam_images_are_dropped():
    rows = [(f"wc/{c}_{i}.png", c, f"w-{c}-{i // 2}") for c in ("bolt", "nut", "screw", "washer") for i in range(40)]
    rows += [("ext/a.png", "bolt", "x-a"), ("ext/b.png", "nut", "x-b"), ("ext/dup.png", "bolt", "w-bolt-3")]
    assignments, dropped = ms.partition(groups_for(rows), "wc/")
    split = {a["image"]: a["split"] for a in assignments}
    assert split["ext/a.png"] == split["ext/b.png"] == "train"
    assert "ext/dup.png" not in split and dropped[0]["image"] == "ext/dup.png"
    assert {split[f"wc/{c}_{i}.png"] for c in ("bolt", "nut", "screw", "washer") for i in range(40)} == {
        "train",
        "valid",
        "test",
    }
    leaks = {}
    for image, value in split.items():
        if image.startswith("wc/"):
            leaks.setdefault(next(g for i, _, g in rows if i == image), set()).add(value)
    assert all(len(v) == 1 for v in leaks.values()), "a webcam group never crosses splits"


def test_combine_prefixes_names_and_groups_and_takes_the_dominant_class_from_the_labels(tmp_path):
    labels = tmp_path / "labels"
    labels.mkdir()
    (labels / "a.txt").write_text("1 0.5 0.5 0.1 0.1\n1 0.2 0.2 0.1 0.1\n2 0.3 0.3 0.1 0.1\n")
    (labels / "b.txt").write_text("")
    rows = [{"image": "a.jpg", "group_id": "g1", "class": "x"}, {"image": "b.jpg", "group_id": "g2", "class": "x"}]
    out = ms.combine_groups("src", rows, labels)
    assert [(r["image"], r["group_id"], r["class"]) for r in out] == [("src/a.jpg", "src:g1", "nut"),
                                                                       ("src/b.jpg", "src:g2", "empty")]  # fmt: skip
    assert ms.combine_groups("src", rows)[0]["class"] == "x"
    assert ms.combine_groups("one", rows)[0]["group_id"] != ms.combine_groups("two", rows)[0]["group_id"]
