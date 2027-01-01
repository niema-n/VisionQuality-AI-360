"""Offline preprocessing, calibration and baseline score tests."""

import io
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmark"))
from models import Baseline, rgb_pixels  # noqa: E402
from worker import calibration, read_image  # noqa: E402


def test_native_grayscale_is_replicated_into_rgb():
    source = io.BytesIO()
    Image.fromarray(np.arange(64, dtype=np.uint8).reshape((8, 8))).save(source, format="PNG")
    rgb = rgb_pixels(source.getvalue(), 16, "L", 8, 8)
    assert rgb.shape == (16, 16, 3)
    np.testing.assert_array_equal(rgb[:, :, 0], rgb[:, :, 2])
    with pytest.raises(ValueError, match="Gold metadata"):
        rgb_pixels(source.getvalue(), 16, "RGB", 8, 8)


def test_read_image_denies_test_and_non_normal_paths(tmp_path):
    with pytest.raises(ValueError, match="official train"):
        read_image(tmp_path, {"relative_image_path": "test/good/000.png", "original_split": "test", "label": "normal"})
    with pytest.raises(ValueError, match="official train"):
        read_image(tmp_path, {
            "relative_image_path": "train/good/000.png", "original_split": "train", "label": "anomalous",
        })


def test_calibration_uses_higher_quantile_and_strict_alert_rule():
    assert calibration([1, 2, 2, 4, 5], 0.75) == {"threshold": 4.0, "false_alerts": 1, "fpr": 0.2}
    with pytest.raises(ValueError, match="finite"):
        calibration([1, float("nan")], 0.95)


def test_baseline_scores_reload(tmp_path):
    rng = np.random.default_rng(42)
    images = [rng.integers(0, 256, size=(64, 64, 3), dtype=np.uint8) for _ in range(5)]
    settings = {"neighbors": 3, "histogram_bins": 16, "hog_pixels_per_cell": 16}
    baseline = Baseline(settings)
    baseline.fit(images)
    instance = tmp_path / "model.joblib"
    baseline.save(instance)
    restored = Baseline(settings)
    restored.load(instance)
    scores = [baseline.score(image) for image in images]
    assert all(np.isfinite(scores))
    np.testing.assert_array_equal(scores, [restored.score(image) for image in images])
