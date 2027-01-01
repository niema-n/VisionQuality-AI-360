"""The coordinate check accepts an exact import and reports every kind of drift."""

import importlib.util
import json
import sys
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "cvat_verify_coordinates", Path(__file__).parents[1] / "tools" / "cvat_verify_coordinates.py"
)
cv = importlib.util.module_from_spec(SPEC)
sys.modules["cvat_verify_coordinates"] = cv
SPEC.loader.exec_module(cv)

SIZES = {"a.png": {"width": 100, "height": 100}}
BOX = ("type_001", 10.0, 20.0, 40.0, 30.0, 350.0)


def check(found):
    return cv.compare({"a.png": [BOX]}, {"a.png": found}, SIZES)


def test_exact_and_two_decimal_rounded_shapes_match():
    assert check([BOX])["problems"] == []
    assert check([("type_001", 10.004, 19.996, 40.0, 30.0, 350.004)])["matched"] == 1


def test_rotation_is_compared_modulo_360():
    shifted = cv.compare({"a.png": [(*BOX[:5], 0.0)]}, {"a.png": [(*BOX[:5], 359.999)]}, SIZES)
    assert shifted["problems"] == []


def test_each_kind_of_drift_is_reported():
    assert check([("type_002", *BOX[1:])])["problems"], "label"
    assert check([("type_001", 10.5, 20.0, 40.0, 30.0, 350.0)])["problems"], "coordinate"
    assert check([("type_001", 10.0, 20.0, 40.0, 30.0, 10.0)])["problems"], "rotation"
    assert check([])["problems"], "missing shape"
    assert check([BOX, BOX])["problems"], "extra shape"
    assert cv.compare({"a.png": [BOX]}, {}, SIZES)["problems"], "missing image"


def test_two_identical_source_boxes_need_two_shapes():
    result = cv.compare({"a.png": [BOX, BOX]}, {"a.png": [BOX]}, SIZES)
    assert result["problems"] and result["matched"] == 1


def test_outside_corners_are_counted_but_not_a_failure():
    shape = ("t", -5.0, 0.0, 20.0, 10.0, 0.0)
    result = cv.compare({"a.png": [shape]}, {"a.png": [shape]}, SIZES)
    assert result["problems"] == [] and result["corners_outside_image"] == 2


def test_convention_matches_the_readme_for_arbitrary_angles(tmp_path):
    angles = ((50, 50, 0.0), (300, 400, 1.2), (80, 90, -2.9), (10, 10, 3.1))
    boxes = [[row, col, 60, 10, phi] for row, col, phi in angles]
    (tmp_path / "mvtec_screws.json").write_text(
        json.dumps({"annotations": [{"bbox": b} for b in boxes], "images": [], "categories": []})
    )
    assert cv.convention_check(tmp_path)["ok"] is True
