"""Pin the image and pixel metrics on synthetic examples."""

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evaluation"))
from metrics import PixelMetrics, bootstrap_weights, image_metrics, wilson  # noqa: E402


def rows(scores, labels):
    return [{"score": score, "anomalous": label, "duplicate_group": str(index), "latency_ms": 4}
            for index, (score, label) in enumerate(zip(scores, labels, strict=True))]


def test_perfect_image_predictions():
    value, curves = image_metrics(rows([1, 2, 3, 4], [False, False, True, True]), 2, 100, 42)
    assert value["confusion"] == {"tp": 2, "tn": 2, "fp": 0, "fn": 0}
    assert [value[key] for key in ("auroc", "ap", "precision", "recall", "specificity", "f1",
                                   "balanced_accuracy", "p95_ms")] == [1, 1, 1, 1, 1, 1, 1, 4]
    assert value["ci95"]["auroc"] == [1, 1]
    assert value["ci95"]["ap"] == [1, 1]
    assert curves["fpr"][:3] == [0, 0, 0]
    assert wilson(0, 20) == pytest.approx([0, .161125158])


def test_constant_scores_and_no_positive_alert():
    value, curves = image_metrics(rows([.5] * 4, [False, False, False, True]), .5, 100, 42)
    assert value["confusion"] == {"tp": 0, "tn": 3, "fp": 0, "fn": 1}
    assert value["ci95"]["precision"] is None
    assert value["precision"] is None
    assert value["f1"] == 0
    assert value["auroc"] == .5
    assert value["ap"] == .25
    assert curves["thresholds"] == [None, .5]


def test_single_class_is_unrankable():
    value, curves = image_metrics(rows([0, 1], [False, False]), .5, 100, 42)
    assert value["bootstrap_valid"] == 0
    assert value["auroc"] is value["ap"] is value["recall"] is curves is None


def test_bootstrap_resamples_dependent_groups_together():
    groups = ["mixed", "mixed", "n1", "n2", "p1", "p2"]
    labels = [False, True, False, False, True, True]
    weights = bootstrap_weights(labels, groups, 100, 42)
    assert np.array_equal(weights, bootstrap_weights(labels, groups, 100, 42))
    assert np.all(weights[:, :2] == 1)
    assert np.all(weights[:, 2:4].sum(axis=1) == 2)
    assert np.all(weights[:, 4:].sum(axis=1) == 2)


@pytest.mark.parametrize(("scores", "expected"), [([2, 1, 0, 0], (1, 1)), ([0, 0, 1, 2], (0, 0))])
def test_perfect_and_reversed_pixel_ranks(scores, expected):
    pixel = PixelMetrics(128, .30, .5)
    pixel.update(np.array(scores).reshape(2, 2), np.array([[True, True], [False, False]]))
    value = pixel.result()
    assert (value["pixel_auroc"], value["aupro"]) == pytest.approx(expected)
    assert value["dice"] == value["iou"] == expected[0]
    assert value["components"] == 1


def test_pixel_equal_scores_have_linear_pro_and_raw_threshold():
    pixel = PixelMetrics(128, .30, None)
    pixel.update(np.ones((2, 2)), np.eye(2, dtype=bool))
    value = pixel.result()
    assert value["aupro"] == pytest.approx(.15)
    assert value["pixel_auroc"] == .5
    assert value["pixel_ap"] == .5
    assert value["dice"] is value["iou"] is None
    assert value["components"] == 1


def test_pixel_empty_masks_are_background():
    pixel = PixelMetrics(128, .30, .5)
    pixel.update(np.ones((2, 2)), np.zeros((2, 2), dtype=bool))
    value = pixel.result()
    assert value["negative_pixels"] == 4
    assert value["overlap_images"] == 0
    assert value["pixel_auroc"] is value["pixel_ap"] is value["aupro"] is value["dice"] is None
