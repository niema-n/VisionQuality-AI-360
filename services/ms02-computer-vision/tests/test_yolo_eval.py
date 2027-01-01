"""The detection metrics are checked on cases whose answers are known by hand."""

import importlib.util
import sys
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location("yolo_eval", Path(__file__).parents[1] / "tools" / "yolo_eval.py")
ye = importlib.util.module_from_spec(SPEC)
sys.modules["yolo_eval"] = ye
SPEC.loader.exec_module(ye)


def rec(image, gts, preds, group=None, source="webcam"):
    return {
        "image": image,
        "group": group or image,
        "source": source,
        "gts": gts,
        "preds": preds,
        "width": 100,
        "height": 100,
    }


def test_iou_known_values():
    assert ye.iou((0, 0, 10, 10), (0, 0, 10, 10)) == 1.0
    assert ye.iou((0, 0, 10, 10), (20, 20, 30, 30)) == 0.0
    assert ye.iou((0, 0, 10, 10), (5, 0, 15, 10)) == pytest.approx(50 / 150)


def test_matching_is_per_class_one_to_one_and_by_confidence():
    gts = [(0, 0, 0, 10, 10)]
    preds = [(0, 0.6, 0, 0, 10, 10), (0, 0.9, 0, 0, 10, 10), (1, 0.8, 0, 0, 10, 10)]
    matches, extra, misses = ye.match_image(gts, preds, 0.5)
    assert [m[0][1] for m in matches] == [0.9] and len(extra) == 2 and misses == []
    assert ye.match_image(gts, preds, 0.5, conf=0.95)[2] == gts, "below the confidence threshold nothing matches"


def test_perfect_detections_give_ap_one_and_map_over_present_classes_only():
    records = [rec("a", [(0, 0, 0, 10, 10), (2, 20, 20, 40, 40)], [(0, 0.9, 0, 0, 10, 10), (2, 0.8, 20, 20, 40, 40)])]
    result = ye.mean_ap(records)
    assert result["per_class"][0]["ap50"] == pytest.approx(1.0) and result["per_class"][1] is None
    assert result["map50"] == pytest.approx(1.0) and result["map50_95"] == pytest.approx(1.0)


def test_false_positive_ranked_first_lowers_ap_and_missing_detections_give_zero():
    records = [rec("a", [(0, 0, 0, 10, 10)], [(0, 0.9, 50, 50, 60, 60), (0, 0.5, 0, 0, 10, 10)])]
    assert ye.average_precision(records, 0, 0.5) == pytest.approx(0.5)
    assert ye.average_precision([rec("b", [(0, 0, 0, 10, 10)], [])], 0, 0.5) == 0.0
    assert ye.average_precision([rec("c", [], [(0, 0.9, 0, 0, 5, 5)])], 0, 0.5) is None


def test_ap_over_iou_grid_penalises_loose_boxes():
    records = [rec("a", [(0, 0, 0, 10, 10)], [(0, 0.9, 0, 0, 10, 8)])]  # IoU 0.8
    result = ye.mean_ap(records)["per_class"][0]
    assert result["ap50"] == pytest.approx(1.0) and result["ap50_95"] == pytest.approx(0.7)


def test_precision_recall_f1_and_confusion_matrix():
    records = [rec("a", [(0, 0, 0, 10, 10), (1, 20, 20, 30, 30)],
                   [(0, 0.9, 0, 0, 10, 10), (2, 0.8, 20, 20, 30, 30), (3, 0.7, 60, 60, 70, 70)])]  # fmt: skip
    counts = ye.class_counts(records, 0.5)
    assert counts[0] == {"tp": 1, "fp": 0, "fn": 0} and counts[1] == {"tp": 0, "fp": 0, "fn": 1}
    assert ye.prf({"tp": 1, "fp": 1, "fn": 0}) == {"precision": 0.5, "recall": 1.0, "f1": pytest.approx(2 / 3)}
    matrix = ye.confusion(records, 0.5)
    assert matrix[0][0] == 1 and matrix[1][2] == 1, "a Nut taken for a Screw"
    assert matrix[4][3] == 1, "a washer false alarm on the background row"


def test_recall_by_size_buckets():
    records = [rec("a", [(0, 0, 0, 10, 10), (0, 0, 0, 60, 60), (0, 0, 0, 200, 200)],
                   [(0, 0.9, 0, 0, 60, 60), (0, 0.9, 0, 0, 200, 200)])]  # fmt: skip
    result = ye.recall_by_size(records, 0.5)
    assert result["small"] == (0.0, 1) and result["medium"] == (1.0, 1) and result["large"] == (1.0, 1)


def test_bootstrap_resamples_groups_and_is_deterministic():
    records = [
        rec(f"i{i}", [(0, 0, 0, 10, 10)], [(0, 0.9, 0, 0, 10, 10)] if i % 2 else [], group=f"g{i // 2}")
        for i in range(20)
    ]
    stat = lambda rs: ye.prf(ye.class_counts(rs, 0.5)[0])["recall"]  # noqa: E731
    first = ye.bootstrap(records, stat, n=200, seed=3)
    assert first == ye.bootstrap(records, stat, n=200, seed=3)
    assert first["estimate"] == 0.5 and first["groups"] == 10 and first["low"] <= 0.5 <= first["high"]
    assert ye.bootstrap([], stat, n=5) is None


def test_report_contains_every_block_the_notebook_prints():
    records = [rec(f"i{i}", [(0, 0, 0, 10, 10), (1, 20, 20, 40, 40)],
                   [(0, 0.9, 0, 0, 10, 10), (1, 0.6, 20, 20, 40, 40)], group=f"g{i}",
                   source="webcam" if i < 3 else "mvtec") for i in range(6)]  # fmt: skip
    out = ye.report(records, 0.5, n_boot=50)
    assert set(out) >= {
        "per_class",
        "map",
        "confusion",
        "recall_by_size",
        "map50_ci",
        "macro_recall_ci",
        "map50_by_source",
    }
    assert out["map50_by_source"] == {"webcam": pytest.approx(1.0), "mvtec": pytest.approx(1.0)}
    assert out["groups"] == 6 and out["per_class"]["Bolt"]["recall"] == 1.0
