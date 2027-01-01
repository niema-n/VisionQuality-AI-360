"""Repeat-factor sampling raises the draws of a rare class without touching other lists or breaking determinism."""

import importlib.util
import sys
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location("class_balance", Path(__file__).parents[1] / "tools" / "class_balance.py")
cb = importlib.util.module_from_spec(SPEC)
sys.modules["class_balance"] = cb
SPEC.loader.exec_module(cb)

# 100 images: 40 bolt, 50 screw, 8 washer, 2 empty
IMAGES = ({f"b{i}": {0} for i in range(40)} | {f"s{i}": {2} for i in range(50)}
          | {f"w{i}": {3} for i in range(8)} | {f"e{i}": set() for i in range(2)})  # fmt: skip


def test_rare_classes_get_larger_factors_and_common_ones_stay_at_one():
    factors = cb.repeat_factors(IMAGES, threshold=0.3)
    assert factors["b0"] == 1.0 and factors["s0"] == 1.0 and factors["e0"] == 1.0
    assert factors["w0"] == pytest.approx((0.3 / 0.08) ** 0.5)


def test_factors_are_capped_and_the_threshold_is_validated():
    assert max(cb.repeat_factors(IMAGES, threshold=1.0, max_repeat=2).values()) == 2.0
    with pytest.raises(ValueError):
        cb.repeat_factors(IMAGES, threshold=0)
    with pytest.raises(ValueError):
        cb.repeat_factors(IMAGES, threshold=1.5)


def test_an_image_takes_the_largest_factor_of_its_classes():
    factors = cb.repeat_factors({"a": {0, 3}, "b": {0}, "c": {0}, "d": {0}, "e": {0}}, threshold=0.5)
    assert factors["a"] > factors["b"] == 1.0


def test_repeats_are_deterministic_and_average_to_the_factor():
    assert cb.repeats("w1", 1.94) == cb.repeats("w1", 1.94)
    mean = sum(cb.repeats(f"img{i}", 1.5) for i in range(4000)) / 4000
    assert mean == pytest.approx(1.5, abs=0.05)
    assert cb.repeats("x", 1.0) == 1 and cb.repeats("x", 3.0) == 3


def test_the_balanced_list_repeats_files_only_and_reports_the_shift():
    paths, report = cb.balanced_train_list(IMAGES, threshold=0.3, max_repeat=3)
    assert set(paths) == set(IMAGES), "no file is added or dropped, only repeated"
    assert paths.count("b0") == 1 and paths.count("w0") >= 1
    assert report["images_with_class_after"][3] > report["images_with_class_before"][3] == 8
    assert report["images_with_class_after"][0] == 40
    assert paths == cb.balanced_train_list(IMAGES, threshold=0.3, max_repeat=3)[0]
