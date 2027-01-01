# ruff: noqa: E501
"""The Pandera gate of the new anomaly datasets rejects leaks (needs pandas, pandera, Pillow: run in the MS03 image)."""
import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("pandera")
pytest.importorskip("PIL")
import pandas as pd  # noqa: E402
import pandera.errors as pe  # noqa: E402
from PIL import Image  # noqa: E402

spec = importlib.util.spec_from_file_location("gate", Path(__file__).resolve().parents[1] / "tools/anomaly_dataset_gate.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def row(i, split, label="normal", group=None, cat="training", sha=None):
    return {"image_id": f"i{i}", "label": label, "scientific_split": split, "image_sha256": sha or f"{i:064x}", "image_valid": True, "license": "permissive: test", "background": "white",
            "duplicate_group": group or f"g{i}", "width": 512, "height": 512, "source_category": cat}


def test_clean_partitions_pass():
    gate.SCHEMA.validate(pd.DataFrame([row(1, "train"), row(2, "validation"), row(3, "test", "anomalous", cat="testing"), row(4, "quarantine", group="g3")]))


def test_anomalous_in_train_is_rejected():
    with pytest.raises(pe.SchemaError):
        gate.SCHEMA.validate(pd.DataFrame([row(1, "train", "anomalous")]))


def test_group_spanning_two_used_partitions_is_rejected():
    with pytest.raises(pe.SchemaError):
        gate.SCHEMA.validate(pd.DataFrame([row(1, "train", group="g"), row(2, "validation", group="g")]))


def test_test_must_be_the_official_testing_set_and_hashes_unique():
    with pytest.raises(pe.SchemaError):
        gate.SCHEMA.validate(pd.DataFrame([row(1, "test", "anomalous", cat="training")]))
    with pytest.raises(pe.SchemaError):
        gate.SCHEMA.validate(pd.DataFrame([row(1, "train", sha="a" * 64), row(2, "validation", sha="a" * 64)]))


def test_dhash_is_stable_and_separates_different_images(tmp_path):
    import numpy as np

    a = Image.fromarray((np.add.outer(np.arange(64), np.arange(64)) * 2 % 255).astype("uint8"))
    b = Image.fromarray(np.random.default_rng(1).integers(0, 255, (64, 64), dtype="uint8"))
    assert gate.dhash(a) == gate.dhash(a.copy())
    assert bin(gate.dhash(a) ^ gate.dhash(b)).count("1") > 20
