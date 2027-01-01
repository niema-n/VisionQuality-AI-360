"""T2.2.2 negative tests for the hardened audit engine (synthetic fixtures only)."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest
from PIL import Image

from ms03_data_engineering.dataset_audit import (
    DEMO_AMBIGUOUS,
    DEMO_NOT_USED,
    DEMO_UNKNOWN,
    DEMO_USED,
    MANIFEST_COLUMNS,
    SCHEMA_VERSION,
    AuditConfig,
    audit_dataset,
)

from conftest import save_image, save_mask


def cfg(config_file: Path, **overrides) -> AuditConfig:
    data = json.loads(config_file.read_text(encoding="utf-8"))
    data.update(overrides)
    return AuditConfig(**data)


def codes(result) -> set[str]:
    return {i["code"] for i in result.quality["issues"]}


def check(result, name: str) -> dict:
    return next(c for c in result.quality["checks"] if c["name"] == name)


def can_symlink(tmp_path: Path) -> bool:
    try:
        os.symlink(tmp_path, tmp_path / "_probe")
    except (OSError, NotImplementedError):
        return False
    (tmp_path / "_probe").unlink()
    return True


# 1. Pixel duplicates across train/test => FAIL even if the files differ.
def test_pixel_duplicate_across_train_test_fails(make_dataset, config_file):
    root = make_dataset()
    with Image.open(root / "train" / "good" / "000.png") as img:
        img.save(root / "test" / "good" / "001.png", compress_level=0)
    result = audit_dataset(root, cfg(config_file))
    assert result.quality["summary"]["n_exact_duplicate_groups"] == 0
    assert result.quality["summary"]["n_train_test_pixel_duplicate_groups"] == 1
    assert "duplicate_train_test_pixel" in codes(result)
    assert check(result, "no_train_test_pixel_duplicates")["status"] == "fail"
    assert result.quality["decision"] == "FAIL"


# 2. Empty dataset => FAIL (even without expected counts).
def test_empty_dataset_fails(tmp_path, config_file):
    root = tmp_path / "empty"
    root.mkdir()
    (root / "license.txt").write_text("x", encoding="utf-8")
    result = audit_dataset(root, cfg(config_file, expected_counts={}))
    assert "empty_dataset" in codes(result)
    assert check(result, "dataset_not_empty")["status"] == "fail"
    assert result.quality["decision"] == "FAIL"


# 3. Missing mandatory licence => FAIL; optional licence => PASS.
def test_missing_license_fails(make_dataset, config_file):
    root = make_dataset()
    (root / "license.txt").unlink()
    result = audit_dataset(root, cfg(config_file))
    assert "missing_license" in codes(result)
    assert check(result, "license_present")["status"] == "fail"
    assert result.quality["decision"] == "FAIL"
    assert audit_dataset(root, cfg(config_file, license_required=False)).quality["decision"] == "PASS"


def test_license_required_without_configured_files_fails(make_dataset, config_file):
    result = audit_dataset(make_dataset(), cfg(config_file, license_files=[]))
    assert result.quality["decision"] == "FAIL"


# 4. Unexpected categories / labels according to an explicit configuration.
def test_unexpected_defect_type_fails(make_dataset, config_file):
    root = make_dataset()
    save_image(root / "test" / "scratch" / "000.png", seed=50)
    save_mask(root / "ground_truth" / "scratch" / "000_mask.png")
    result = audit_dataset(root, cfg(config_file, allowed_defect_types=["good", "crack"], expected_counts={}))
    assert "unexpected_defect_type" in codes(result)
    assert check(result, "allowed_layout_and_labels")["status"] == "fail"
    assert result.quality["decision"] == "FAIL"


def test_unexpected_train_label_fails(make_dataset, config_file):
    root = make_dataset()
    save_image(root / "train" / "crack" / "000.png", seed=51)
    save_mask(root / "ground_truth" / "crack" / "train_extra_mask.png")
    result = audit_dataset(root, cfg(config_file, allowed_train_defect_types=["good"], expected_counts={}))
    assert "unexpected_train_label" in codes(result)
    assert result.quality["decision"] == "FAIL"


def test_unexpected_split_fails(make_dataset, config_file):
    root = make_dataset()
    save_image(root / "validation" / "good" / "000.png", seed=52)
    result = audit_dataset(root, cfg(config_file))
    assert "unexpected_split" in codes(result)
    assert result.quality["decision"] == "FAIL"


def test_invalid_configuration_rejected(config_file):
    with pytest.raises(ValueError):
        cfg(config_file, allowed_splits=["train", "validation"])
    with pytest.raises(ValueError):
        cfg(config_file, previously_seen_demo=["../outside.png"])
    with pytest.raises(ValueError):
        cfg(config_file, expected_counts={"train/good": -1})


# 5. Symbolic links and resolved paths outside the root are refused.
def test_symlink_in_dataset_fails(make_dataset, config_file, tmp_path):
    if not can_symlink(tmp_path):
        pytest.skip("symbolic links not supported on this platform/user")
    root = make_dataset()
    outside = save_image(tmp_path / "outside" / "secret.png", seed=60)
    os.symlink(outside, root / "test" / "good" / "005.png")
    os.symlink(tmp_path / "outside", root / "train" / "linked_dir", target_is_directory=True)
    result = audit_dataset(root, cfg(config_file))
    assert "symlink_not_allowed" in codes(result)
    assert all("secret" not in r["relative_image_path"] for r in result.records)
    assert "test/good/005.png" not in {r["relative_image_path"] for r in result.records}
    assert check(result, "no_symlinks_or_escapes")["status"] == "fail"
    assert result.quality["decision"] == "FAIL"


# 6. Ambiguous demo matches are detected and nothing is marked as used.
def test_ambiguous_demo_match(make_dataset, config_file, tmp_path):
    root = make_dataset()
    shutil.copyfile(root / "train" / "good" / "000.png", root / "train" / "good" / "002.png")  # same-split duplicate
    demo = tmp_path / "demo"
    demo.mkdir()
    shutil.copyfile(root / "train" / "good" / "000.png", demo / "a.png")
    result = audit_dataset(root, cfg(config_file), demo_training_dir=demo)
    dt = result.quality["demo_traceability"]["demo_training"]
    assert dt["n_ambiguous"] == 1 and dt["n_matched"] == 0 and dt["complete"] is False
    assert dt["ambiguous"][0]["candidate_image_ids"] == ["toyset-widget-train-good-000", "toyset-widget-train-good-002"]
    statuses = {r["relative_image_path"]: r["demo_training_status"] for r in result.records}
    assert statuses["train/good/000.png"] == statuses["train/good/002.png"] == DEMO_AMBIGUOUS
    assert not any(r["used_in_demo_training"] for r in result.records)
    assert "demo_match_ambiguous" in codes(result)


# 7. Unknown traceability vs confirmed non-use.
def test_demo_traceability_unknown_without_evidence(make_dataset, config_file):
    result = audit_dataset(make_dataset(), cfg(config_file))
    assert {r["demo_training_status"] for r in result.records} == {DEMO_UNKNOWN}
    assert result.quality["demo_traceability"]["demo_training"] is None


def test_demo_traceability_confirmed_not_used(make_dataset, config_file, tmp_path):
    root = make_dataset()
    demo = tmp_path / "demo"
    demo.mkdir()
    shutil.copyfile(root / "train" / "good" / "001.png", demo / "x.png")
    result = audit_dataset(root, cfg(config_file), demo_training_dir=demo)
    statuses = {r["relative_image_path"]: r["demo_training_status"] for r in result.records}
    assert statuses.pop("train/good/001.png") == DEMO_USED
    assert set(statuses.values()) == {DEMO_NOT_USED}
    assert result.quality["summary"]["demo_training_status"] == {DEMO_USED: 1, DEMO_NOT_USED: 6}


def test_demo_traceability_unknown_when_evidence_incomplete(make_dataset, config_file, tmp_path):
    root = make_dataset()
    demo = tmp_path / "demo"
    demo.mkdir()
    shutil.copyfile(root / "train" / "good" / "001.png", demo / "x.png")
    save_image(demo / "not_in_dataset.png", seed=777)
    result = audit_dataset(root, cfg(config_file), demo_training_dir=demo)
    statuses = [r["demo_training_status"] for r in result.records if r["relative_image_path"] != "train/good/001.png"]
    assert set(statuses) == {DEMO_UNKNOWN}
    assert "demo_file_unmatched" in codes(result)


def test_missing_demo_dir_is_rejected(make_dataset, config_file, tmp_path):
    with pytest.raises(ValueError):
        audit_dataset(make_dataset(), cfg(config_file), demo_training_dir=tmp_path / "nope")


# Schema versioning: additive change, documented.
def test_manifest_schema_is_versioned_and_additive(make_dataset, config_file):
    result = audit_dataset(make_dataset(), cfg(config_file))
    assert SCHEMA_VERSION == "1.1"
    assert result.profile["schema_version"] == result.quality["schema_version"] == "1.1"
    assert MANIFEST_COLUMNS[-1] == "demo_training_status"
    assert MANIFEST_COLUMNS.index("previously_seen_demo") == 17  # T2.1 column positions unchanged
