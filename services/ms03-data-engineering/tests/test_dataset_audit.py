"""T2.1.6 qualification tests for the MS03 dataset audit (synthetic fixtures only)."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pandas as pd
import pytest
from conftest import SIZE, save_image, save_mask, tree_hashes

from ms03_data_engineering.dataset_audit import (
    MANIFEST_COLUMNS,
    AuditConfig,
    audit_dataset,
    main,
    make_image_id,
    sha256_file,
    write_outputs,
)


def run(root: Path, config_file: Path, **kw):
    return audit_dataset(root, AuditConfig.from_file(config_file), **kw)


def codes(result) -> set[str]:
    return {i["code"] for i in result.quality["issues"]}


# ----------------------------------------------------------------------------- counting
def test_counts_on_valid_dataset(make_dataset, config_file):
    result = run(make_dataset(), config_file)
    q = result.quality
    assert q["decision"] == "PASS", q["issues"]
    assert q["summary"]["n_images"] == 7
    assert (q["summary"]["n_normal"], q["summary"]["n_anomalous"], q["summary"]["n_masks"]) == (5, 2, 2)
    assert result.profile["tree"] == {"ground_truth": 2, "test/crack": 2, "test/good": 2, "train/good": 3}
    assert result.profile["license_present"] and result.profile["readme_present"]
    assert result.profile["image_dimensions"] == {f"{SIZE[0]}x{SIZE[1]}": 7}


def test_expected_count_mismatch_fails(make_dataset, config_file):
    root = make_dataset()
    (root / "train" / "good" / "002.png").unlink()
    result = run(root, config_file)
    assert result.quality["decision"] == "FAIL"
    check = next(c for c in result.quality["checks"] if c["name"] == "expected_counts")
    assert check["details"]["train/good"] == {"expected": 3, "observed": 2, "ok": False}


# ----------------------------------------------------------------------------- image / mask association
def test_image_mask_association(make_dataset, config_file):
    records = {r["relative_image_path"]: r for r in run(make_dataset(), config_file).records}
    crack = records["test/crack/001.png"]
    assert crack["relative_mask_path"] == "ground_truth/crack/001_mask.png"
    assert crack["mask_valid"] is True and crack["label"] == "anomalous"
    assert crack["defect_area_ratio"] == pytest.approx((4 * 3) / (SIZE[0] * SIZE[1]))
    good = records["test/good/000.png"]
    assert good["relative_mask_path"] == "" and good["mask_valid"] is None and good["defect_area_ratio"] == 0.0


def test_missing_and_orphan_masks(make_dataset, config_file):
    root = make_dataset()
    (root / "ground_truth" / "crack" / "000_mask.png").unlink()
    save_mask(root / "ground_truth" / "crack" / "999_mask.png")
    result = run(root, config_file)
    assert {"missing_mask", "orphan_mask"} <= codes(result)
    assert result.quality["summary"]["n_orphan_masks"] == 1
    assert result.quality["decision"] == "FAIL"


@pytest.mark.parametrize(
    ("mask_kwargs", "expected_code"),
    [
        ({"box": (0, 0, 0, 0)}, "mask_empty"),
        ({"value": 128}, "mask_non_binary_values"),
        ({"size": (8, 8)}, "mask_size_mismatch"),
    ],
)
def test_invalid_masks(make_dataset, config_file, mask_kwargs, expected_code):
    root = make_dataset()
    save_mask(root / "ground_truth" / "crack" / "001_mask.png", **mask_kwargs)
    result = run(root, config_file)
    record = next(r for r in result.records if r["relative_image_path"] == "test/crack/001.png")
    assert record["mask_valid"] is False
    assert expected_code in record["issues"]
    assert result.quality["segmentation_readiness"]["ready"] is False


# ----------------------------------------------------------------------------- identifiers
def test_image_ids_unique_and_deterministic(make_dataset, config_file):
    result = run(make_dataset(), config_file)
    ids = [r["image_id"] for r in result.records]
    assert len(ids) == len(set(ids))
    assert "toyset-widget-test-crack-000" in ids
    assert make_image_id("MVTec AD", "Bottle", "test", "broken_large", "000") == "mvtec_ad-bottle-test-broken_large-000"


# ----------------------------------------------------------------------------- duplicates
def test_train_test_duplicate_detected(make_dataset, config_file):
    root = make_dataset()
    shutil.copyfile(root / "train" / "good" / "000.png", root / "test" / "good" / "001.png")
    result = run(root, config_file)
    assert result.quality["summary"]["n_train_test_duplicate_groups"] == 1
    assert "duplicate_train_test" in codes(result)
    assert result.quality["decision"] == "FAIL"


def test_same_split_duplicate_is_warning(make_dataset, config_file):
    root = make_dataset()
    shutil.copyfile(root / "train" / "good" / "000.png", root / "train" / "good" / "002.png")
    result = run(root, config_file)
    assert result.quality["summary"]["n_exact_duplicate_groups"] == 1
    assert result.quality["summary"]["n_train_test_duplicate_groups"] == 0
    assert result.quality["decision"] == "PASS"


def test_pixel_duplicate_with_different_encoding(make_dataset, config_file):
    root = make_dataset()
    src = root / "train" / "good" / "000.png"
    from PIL import Image

    with Image.open(src) as img:
        img.save(root / "test" / "good" / "001.png", format="PNG", compress_level=0)
    result = run(root, config_file)
    assert result.quality["summary"]["n_exact_duplicate_groups"] == 0
    assert result.quality["summary"]["n_pixel_duplicate_groups"] == 1


# ----------------------------------------------------------------------------- invalid images
@pytest.mark.parametrize(
    ("writer", "expected_code"),
    [
        (lambda p: p.write_bytes(b""), "empty_file"),
        (lambda p: p.write_bytes(b"not an image at all"), "undecodable"),
        (lambda p: p.write_bytes(p.read_bytes()[:60]), "undecodable"),
        (lambda p: save_image(p, seed=7, fmt="JPEG"), "format_extension_mismatch"),
    ],
    ids=["empty", "garbage", "truncated", "jpeg_as_png"],
)
def test_invalid_images_detected(make_dataset, config_file, writer, expected_code):
    root = make_dataset()
    target = root / "train" / "good" / "001.png"
    writer(target)
    result = run(root, config_file)
    record = next(r for r in result.records if r["relative_image_path"] == "train/good/001.png")
    assert record["image_valid"] is False
    assert expected_code in record["issues"]
    assert result.quality["decision"] == "FAIL"


def test_dimension_outlier_is_reported(make_dataset, config_file):
    root = make_dataset()
    save_image(root / "train" / "good" / "001.png", seed=1, size=(20, 20))
    result = run(root, config_file)
    assert "dimension_outlier" in codes(result)


# ----------------------------------------------------------------------------- hashing
def test_sha256_matches_hashlib(make_dataset, config_file):
    root = make_dataset()
    result = run(root, config_file)
    path = root / "test" / "crack" / "000.png"
    expected = hashlib.sha256(path.read_bytes()).hexdigest()
    assert sha256_file(path) == expected
    record = next(r for r in result.records if r["relative_image_path"] == "test/crack/000.png")
    assert record["image_sha256"] == expected
    assert record["mask_sha256"] == hashlib.sha256((root / record["relative_mask_path"]).read_bytes()).hexdigest()
    sha_rows = {r["relative_path"]: r for r in result.sha_rows}
    assert len(sha_rows) == 7 + 2 + 2  # images + masks + licence/readme
    assert sha_rows["license.txt"]["file_kind"] == "license"


# ----------------------------------------------------------------------------- demo traceability
def test_previously_seen_demo_and_training_match(make_dataset, config_file, tmp_path):
    root = make_dataset()
    demo = tmp_path / "demo_media"
    demo.mkdir()
    shutil.copyfile(root / "train" / "good" / "000.png", demo / "uuid-a.png")  # byte-identical copy
    from PIL import Image

    with Image.open(root / "train" / "good" / "001.png") as img:  # re-encoded copy
        img.save(demo / "uuid-b.png", compress_level=0)
    save_image(demo / "uuid-c.png", seed=999)  # unknown image
    result = run(root, config_file, demo_training_dir=demo)
    seen = sorted(r["relative_image_path"] for r in result.records if r["previously_seen_demo"])
    assert seen == ["test/crack/000.png", "test/good/000.png"]
    dt = result.quality["demo_traceability"]["demo_training"]
    assert (dt["n_demo_files"], dt["n_matched"], dt["unmatched_files"]) == (3, 2, ["uuid-c.png"])
    assert dt["matched_by"] == {"file_sha256": 1, "pixel_sha256": 1}
    assert sum(r["used_in_demo_training"] for r in result.records) == 2


# ----------------------------------------------------------------------------- reproducibility & read-only
def test_manifest_reproducible(make_dataset, config_file, tmp_path):
    root = make_dataset()
    out1, out2 = tmp_path / "out1", tmp_path / "out2"
    hashes1 = write_outputs(run(root, config_file), out1)
    hashes2 = write_outputs(run(root, config_file), out2)
    assert hashes1 == hashes2
    assert set(hashes1) == {"dataset_inventory.csv", "dataset_inventory.parquet", "dataset_profile.json",
                            "dataset_quality_report.json", "dataset_sha256.csv"}
    frame = pd.read_parquet(out1 / "dataset_inventory.parquet")
    assert list(frame.columns) == MANIFEST_COLUMNS and len(frame) == 7
    csv_frame = pd.read_csv(out1 / "dataset_inventory.csv")
    assert list(csv_frame.columns) == MANIFEST_COLUMNS
    assert csv_frame["image_sha256"].tolist() == frame["image_sha256"].tolist()
    csv_ids = pd.read_csv(out1 / "dataset_inventory.csv")["image_id"].tolist()
    assert csv_ids == sorted(csv_ids) == frame["image_id"].tolist()
    assert not any(Path(p).is_absolute() for p in frame["relative_image_path"])


def test_audit_is_read_only_and_cli(make_dataset, config_file, tmp_path):
    root = make_dataset()
    before = tree_hashes(root)
    assert main(["--dataset-root", str(root), "--config", str(config_file), "--output-dir", str(tmp_path / "o")]) == 0
    assert tree_hashes(root) == before
    meta = json.loads((tmp_path / "o" / "audit_run_metadata.json").read_text(encoding="utf-8"))
    assert meta["decision"] == "PASS" and str(tmp_path) not in json.dumps(meta)
    # Output inside the dataset root is refused.
    assert main(["--dataset-root", str(root), "--config", str(config_file), "--output-dir", str(root / "x")]) == 2
    assert not (root / "x").exists()
