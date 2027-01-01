"""The classical proposal finds a part on a plain background, ignores border regions and measures itself."""

import importlib.util
import sys
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location("autobox", Path(__file__).parents[1] / "tools" / "autobox.py")
ab = importlib.util.module_from_spec(SPEC)
sys.modules["autobox"] = ab
SPEC.loader.exec_module(ab)


def test_pure_helpers_threshold_regions_and_overlap():
    assert 10 <= ab.otsu([10] * 50 + [200] * 50) < 200
    mask = [[False, True, True, False], [False, False, False, False], [True, False, False, True]]
    assert sorted(len(r) for r in ab.regions(mask)) == [1, 1, 2]
    assert ab.iou((0, 0, 1, 1), (0, 0, 1, 1)) == 1 and ab.iou((0, 0, 0.5, 0.5), (0.5, 0.5, 1, 1)) == 0
    assert ab.iou((0, 0, 1, 1), (0, 0, 0.5, 1)) == pytest.approx(0.5)
    grown = ab.dilate([[False, False, False], [False, True, False], [False, False, False]], 1)
    assert all(all(row) for row in grown)
    assert ab.yolo_box("2 0.5 0.5 0.2 0.4") == pytest.approx((0.4, 0.3, 0.6, 0.7))


def image(path, bright_corner=False):
    pil = pytest.importorskip("PIL.Image")
    draw = pytest.importorskip("PIL.ImageDraw")
    picture = pil.new("L", (320, 240), 200)
    painter = draw.Draw(picture)
    painter.rectangle([120, 90, 200, 150], fill=40)  # the part
    if bright_corner:
        painter.rectangle([0, 0, 60, 240], fill=20)  # a dark band touching the border (paper edge, rotation corner)
    picture.save(path)
    return picture


def test_a_dark_part_on_a_plain_background_is_boxed_closely(tmp_path):
    image(tmp_path / "a.png")
    found = ab.propose(tmp_path / "a.png")
    assert found is not None
    assert ab.iou(found["box"], (120 / 320, 90 / 240, 201 / 320, 151 / 240)) > 0.75


def test_a_region_touching_the_border_is_not_taken_for_the_part(tmp_path):
    image(tmp_path / "b.png", bright_corner=True)
    found = ab.propose(tmp_path / "b.png")
    assert found is not None and found["box"][0] > 0.25, "the band at the left edge is ignored"


def test_an_empty_background_gives_no_proposal(tmp_path):
    pil = pytest.importorskip("PIL.Image")
    pil.new("L", (320, 240), 180).save(tmp_path / "empty.png")
    assert ab.propose(tmp_path / "empty.png") is None


def test_evaluate_reports_iou_shares_on_labelled_single_part_images(tmp_path):
    (tmp_path / "images").mkdir()
    image(tmp_path / "images" / "p1.png")
    (tmp_path / "labels").mkdir()
    (tmp_path / "labels" / "p1.txt").write_text("3 0.5 0.5 0.25 0.25\n")
    report = ab.evaluate(tmp_path, n=5)
    assert report["images"] == 1 and report["iou_ge_0.5"] == 1.0 and report["median_iou_per_class"]["Washer"] > 0.5
