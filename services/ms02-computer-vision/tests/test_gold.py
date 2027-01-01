"""Verify the strict Gold allowlist without opening any test manifests."""

import hashlib
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmark"))
from common import canonical_json, read_json, sha256, write_json  # noqa: E402
from gold import prepare, validate_rows, verify_disjoint  # noqa: E402


def row(split, number, release):
    return {
        "dataset_id": release["dataset_id"], "gold_version": release["versions"]["gold"],
        "dataset_version": release["versions"]["silver"], "scientific_split": split, "original_split": "train",
        "label": "normal", "defect_type": "good", "relative_mask_path": None, "image_id": f"image-{number}",
        "duplicate_group": f"group-{number}", "relative_image_path": f"train/good/{number}.png",
        "image_sha256": str(number) * 64, "pixel_sha256": str(number + 2) * 64, "pixel_mode": "L",
        "width": 8, "height": 8, "previously_seen_demo": False, "used_in_demo_training": False,
        "demo_training_status": "unknown",
    }


@pytest.mark.parametrize("field,value", [("scientific_split", "test"), ("original_split", "test"),
                                        ("label", "anomalous"), ("relative_image_path", "test/good/file.png"),
                                        ("relative_mask_path", "ground_truth/file.png")])
def test_reject_test_or_anomalous_rows(field, value):
    release = {"dataset_id": "mvtec_ad-bottle", "versions": {"gold": "g", "silver": "s"}}
    invalid = {**row("train", 1, release), field: value}
    with pytest.raises(ValueError):
        validate_rows(pd.DataFrame([invalid]), "train", release, 1)
    with pytest.raises(ValueError):
        validate_rows(pd.DataFrame([invalid]), "test", release, 1)


def test_reject_pixel_duplicates_between_train_and_validation():
    release = {"dataset_id": "mvtec_ad-bottle", "versions": {"gold": "g", "silver": "s"}}
    train, val = row("train", 1, release), row("validation", 2, release)
    val["pixel_sha256"] = train["pixel_sha256"]
    with pytest.raises(ValueError, match="pixel_sha256"):
        verify_disjoint([train], [val])


def test_prepare_opens_only_authorized_manifests(tmp_path, monkeypatch):
    identity = {"dataset_id": "mvtec_ad-bottle", "gold_schema": "1.0", "silver_version": "s",
                "silver_checksums_sha256": "checksum", "split_config": {"seed": 42, "validation_percent": 20}}
    gold_version = hashlib.sha256(canonical_json(identity)).hexdigest()
    release = {"dataset_id": "mvtec_ad-bottle", "versions": {"gold": gold_version, "silver": "s"},
               "sha256": {"bronze_silver_checksums": "checksum"}}
    write_json(tmp_path / "provenance.json", {**identity, "gold_version": gold_version})
    pd.DataFrame([row("train", 1, release)]).to_parquet(tmp_path / "train.parquet")
    pd.DataFrame([row("validation", 2, release)]).to_parquet(tmp_path / "validation.parquet")
    (tmp_path / "test-official.parquet").write_bytes(b"unreadable sentinel")
    checksums = {name: sha256(tmp_path / name) for name in ("provenance.json", "train.parquet", "validation.parquet")}
    write_json(tmp_path / "checksums.json", checksums)
    release["sha256"]["gold_checksums"] = sha256(tmp_path / "checksums.json")
    write_json(tmp_path / "release.json", release)
    original = pd.read_parquet
    opened = []

    def read_only_cohort(path, **kwargs):
        assert path.name in {"train.parquet", "validation.parquet"}
        opened.append(path.name)
        return original(path, **kwargs)

    monkeypatch.setattr(pd, "read_parquet", read_only_cohort)
    output = tmp_path / "cohort.json"
    config = {"seed": 42, "products": {"bottle": {"train": 1, "validation": 1}}}
    prepare(tmp_path, output, "bottle", config)
    assert opened == ["train.parquet", "validation.parquet"]
    assert set(read_json(output)["cohorts"]) == {"train", "validation"}
    (tmp_path / "train.parquet").write_bytes(b"changed")
    with pytest.raises(ValueError, match="checksum"):
        prepare(tmp_path, output, "bottle", config)
