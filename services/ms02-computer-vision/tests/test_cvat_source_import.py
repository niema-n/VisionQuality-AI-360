"""CVAT rotated rectangles must reproduce the MVTec README geometry; YOLO archives must be CVAT-readable."""

import importlib.util
import json
import math
import sys
import zipfile
from pathlib import Path

import pytest

TOOLS = Path(__file__).parents[1] / "tools"
SPEC = importlib.util.spec_from_file_location("cvat_source_import", TOOLS / "cvat_source_import.py")
ci = importlib.util.module_from_spec(SPEC)
sys.modules["cvat_source_import"] = ci
SPEC.loader.exec_module(ci)


def readme_corners(row, col, w, h, phi):
    """Corners from the README definition: width axis at angle phi counter-clockwise on screen (y down)."""
    ux, uy = math.cos(phi), -math.sin(phi)
    vx, vy = -uy, ux
    return [(col + sx * w / 2 * ux + sy * h / 2 * vx, row + sx * w / 2 * uy + sy * h / 2 * vy)
            for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]  # fmt: skip


@pytest.mark.parametrize("phi", [0.0, math.pi / 2, -math.pi / 2, math.pi, 0.7, -2.4, 3.0])
def test_cvat_rotation_reproduces_the_readme_corners(tmp_path, phi):
    root = tmp_path / "mv"
    root.mkdir()
    box = [300.0, 500.0, 120.0, 30.0, phi]
    doc = {"images": [{"id": 1, "file_name": "a.png", "width": 1920, "height": 1440}],
           "categories": [{"id": 1, "name": "type_001"}],
           "annotations": [{"id": 1, "image_id": 1, "category_id": 1, "bbox": box}]}  # fmt: skip
    (root / "mvtec_screws.json").write_text(json.dumps(doc))
    _, rows = ci.mvtec_rows(root)
    _, x1, y1, x2, y2, rotation = rows[0]["boxes"][0]
    assert (x2 - x1, y2 - y1) == pytest.approx((120, 30)) and 0 <= rotation < 360
    got = sorted(round(v, 4) for p in ci.corners(x1, y1, x2, y2, rotation) for v in p)
    want = sorted(round(v, 4) for p in readme_corners(*box) for v in p)
    assert got == pytest.approx(want, abs=1e-3)


def test_xml_is_well_formed_and_carries_rotation_label_and_exact_names():
    import xml.etree.ElementTree as ET

    rows = [{"name": 'a"b&c.png', "width": 10, "height": 10, "boxes": [("type_001", 1, 2, 3, 4, 45.0)]}]
    root = ET.fromstring(ci.cvat_xml(rows).split("?>", 1)[1])
    image = root.find("image")
    assert image.get("name") == 'a"b&c.png'
    box = image.find("box")
    assert box.get("label") == "type_001" and box.get("rotation") == "45.00" and box.get("xbr") == "3.00"


def test_limit_takes_the_first_images_by_name(tmp_path):
    root = tmp_path / "mv"
    root.mkdir()
    doc = {"images": [{"id": i, "file_name": f"s{i}.png", "width": 5, "height": 5} for i in (3, 1, 2)],
           "categories": [{"id": 1, "name": "type_001"}], "annotations": []}  # fmt: skip
    (root / "mvtec_screws.json").write_text(json.dumps(doc))
    assert [r["name"] for r in ci.mvtec_rows(root, 2)[1]] == ["s1.png", "s2.png"]


def test_yolo_archive_rewrites_relative_paths_and_keeps_class_order(tmp_path):
    root = tmp_path / "rf"
    for split in ("train", "valid"):
        (root / split / "images").mkdir(parents=True)
        (root / split / "labels").mkdir(parents=True)
        (root / split / "images" / "a.jpg").write_bytes(b"x")
        (root / split / "labels" / "a.txt").write_text("1 0.5 0.5 0.1 0.1")
    (root / "data.yaml").write_text("train: ../train/images\nval: ../valid/images\nnc: 2\nnames: ['bolt', 'nut']\n")
    names = ci.yolo_archive(root, tmp_path / "out.zip")
    assert names == ["bolt", "nut"]
    with zipfile.ZipFile(tmp_path / "out.zip") as z:
        config = z.read("data.yaml").decode()
        assert (
            "../" not in config
            and "nc:" not in config
            and "train: train/images" in config
            and "val: valid/images" in config
        )
        assert "valid/labels/a.txt" in z.namelist()


def test_ready_dataset_keeps_original_names_turns_polygons_into_boxes_and_never_touches_the_source(tmp_path):
    root = tmp_path / "rf"
    (root / "train" / "images").mkdir(parents=True)
    (root / "train" / "labels").mkdir()
    (root / "data.yaml").write_text("names: ['hex-bolt', 'undefined']\n")
    (root / "train" / "images" / "a.jpg").write_bytes(b"jpeg")
    (root / "train" / "labels" / "a.txt").write_text("0 0.5 0.5 0.2 0.2\n1 0.1 0.1 0.3 0.1 0.3 0.3 0.1 0.3\n")
    source = {"format": "yolo", "name": "t", "class_mapping": {}}
    names, images = ci.ready_dataset(source, root, tmp_path / "ready")
    assert names == ["hex-bolt", "undefined"] and [p.name for p in images] == ["a.jpg"]
    lines = (tmp_path / "ready" / "labels" / "a.txt").read_text().splitlines()
    assert lines[0] == "0 0.500000 0.500000 0.200000 0.200000"
    assert lines[1].split()[0] == "1" and len(lines[1].split()) == 5
    assert (root / "train" / "labels" / "a.txt").read_text().count("\n") == 2, "the source is unchanged"
