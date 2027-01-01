# ruff: noqa: E501
"""Leak controls and metric helpers of the Screw experiments (pure NumPy/pandas)."""
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
spec = importlib.util.spec_from_file_location("screw_experiments", TOOLS / "screw_experiments.py")
se = importlib.util.module_from_spec(spec)
sys.modules["screw_experiments"] = se
spec.loader.exec_module(se)
SPLIT = json.loads((Path(__file__).resolve().parents[3] / "experiments/l15c3/screw_dev_confirm_split.json").read_text(encoding="utf-8"))


def test_access_refuses_forbidden_and_unlisted_ids_and_logs_reads():
    access = se.Access({"a", "b"}, {"c"})
    access.check("a")
    for bad in ("c", "zzz"):
        with pytest.raises(se.LeakError):
            access.check(bad)
    assert access.read_ids == ["a"]
    with pytest.raises(se.LeakError):
        se.Access({"a"}, {"a"})


def test_the_real_split_is_disjoint_complete_and_stratified():
    dev, confirm = set(SPLIT["dev"]), set(SPLIT["confirm"])
    assert not dev & confirm and len(dev) == 82 and len(confirm) == 78
    for part in ("dev", "confirm"):
        by = SPLIT["summary"][part]["by_defect"]
        assert set(by) == {"good", "manipulated_front", "scratch_head", "scratch_neck", "thread_side", "thread_top"} and min(by.values()) >= 11


def test_thresholds_use_only_normals_and_are_deterministic():
    val = list(np.linspace(1.0, 2.0, 64))
    dev_normals = [1.5] * 21
    t = se.thresholds(val, dev_normals)
    assert t["val_q95"] == pytest.approx(np.quantile(val, 0.95, method="higher")) and t["val_q99"] >= t["val_q95"]
    assert se.thresholds(val, dev_normals) == t


def test_operating_point_metrics_and_wilson():
    meta = pd.DataFrame({"image_id": list("abcdef"), "label": ["normal", "normal", "anomalous", "anomalous", "anomalous", "anomalous"], "defect_type": ["good", "good", "x", "x", "y", "y"], "defect_area_ratio": [0, 0, .1, .2, .3, .4]})
    scores = {"a": 1.0, "b": 2.5, "c": 3.0, "d": 1.5, "e": 4.0, "f": 5.0}
    op = se.operating_point(scores, meta, 2.0)
    assert (op["tp"], op["fn"], op["fp"], op["tn"]) == (3, 1, 1, 1) and op["recall"] == 0.75 and op["fpr"] == 0.5
    lo, hi = se.wilson(0, 21)
    assert lo == 0 and 0.15 < hi < 0.17  # zero false alerts in 21 normals still allows ~15 %
    assert se.auroc([3, 4, 5], [1, 2]) == 1.0 and se.auroc([1], [1]) == 0.5
    m = se.metrics_for(scores, meta, {"val_q95": 2.0, "val_q99": 2.0, "norm_q90": 2.0})
    assert set(m["by_defect_type"]) == {"x", "y"}
