"""Scientific split invariants, qualification failures and atomic Gold publication."""

import json

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from ms03_data_engineering.application import pipeline
from ms03_data_engineering.application.gold import run_gold
from ms03_data_engineering.application.scientific_splits import ScientificConflict, SplitConfig, assign_splits, scan_duplicates
from ms03_data_engineering.dataset_audit import inspect_image, sha256_file
from test_pipeline import audited as audited


def _sample() -> pd.DataFrame:
    return pd.DataFrame({
        "image_id": ["a", "b", "c", "d", "e", "f", "x", "y", "z"],
        "original_split": ["train"] * 6 + ["test"] * 3,
        "label": ["normal"] * 8 + ["anomalous"],
        "previously_seen_demo": [False] * 6 + [True, False, False],
        "used_in_demo_training": [False] * 9,
        "demo_training_status": ["confirmed_not_used"] * 8 + ["unknown"],
    })


def test_split_reproducible_and_propagates_exposure_to_confirmed_test_group():
    rows = _sample()
    report = {"exact": [{"left": "a", "right": "b"}, {"left": "x", "right": "y"}], "perceptual_candidates": []}
    first, details = assign_splits(rows, report, SplitConfig())
    second, _ = assign_splits(rows.iloc[::-1], report, SplitConfig())
    pd.testing.assert_frame_equal(first.reset_index(drop=True), second.reset_index(drop=True))
    by_id = first.set_index("image_id")
    assert by_id.loc["a", "scientific_split"] == by_id.loc["b", "scientific_split"]
    assert set(first.loc[first.scientific_split.eq("test"), "image_id"]) == {"x", "y", "z"}
    assert by_id.loc["x", "primary_exclusion"] == "known_or_possible_exposure"
    assert by_id.loc["y", "primary_exclusion"] == "confirmed_group_exposure"
    assert by_id.loc["z", "primary_exclusion"] == ""
    assert details["confirmed_groups"] == {"a": ["a", "b"], "x": ["x", "y"]}


@pytest.mark.parametrize("kind", ["encoded_duplicate", "near_duplicate"])
def test_actual_decoded_or_perceptual_duplicate_across_official_splits_blocks(tmp_path, kind):
    image = np.random.default_rng(17).integers(0, 256, (96, 96), dtype=np.uint8)
    Image.fromarray(image).save(tmp_path / "train.png", compress_level=0)
    other = image.copy()
    if kind == "near_duplicate":
        other[0, 0] ^= 1
    Image.fromarray(other).save(tmp_path / "test.png", compress_level=9)
    records = []
    for kind_of_split in ("train", "test"):
        path = tmp_path / f"{kind_of_split}.png"
        records.append({
            "image_id": kind_of_split, "relative_image_path": path.name, "original_split": kind_of_split,
            "image_sha256": sha256_file(path), "pixel_sha256": inspect_image(path).pixel_sha256, "label": "normal",
        })
    frame = pd.DataFrame(records)
    report = scan_duplicates(frame, tmp_path)
    if kind == "encoded_duplicate":
        assert report["exact"][0]["pixel_match"]
        assert not report["exact"][0]["byte_match"]
    else:
        assert report["perceptual_candidates"][0]["verdict"] == "confirmed"
    with pytest.raises(ScientificConflict) as exc:
        assign_splits(frame, report, SplitConfig())
    assert len(exc.value.report["official_conflicts"]) == 1


def test_anomaly_in_official_train_is_rejected():
    rows = _sample()
    rows.loc[0, "label"] = "anomalous"
    with pytest.raises(ScientificConflict, match="normal train"):
        assign_splits(rows, {"exact": [], "perceptual_candidates": []}, SplitConfig())


def _roots(audited, tmp_path):
    settings, catalog, _, _ = audited
    silver = tmp_path.parent / f"{tmp_path.name}-silver"
    gold = tmp_path.parent / f"{tmp_path.name}-gold"
    published = pipeline.run_pipeline("toy-set", catalog, settings, silver)
    return silver, gold, published["dataset_version"]


def test_malformed_silver_fails_closed(audited, tmp_path):
    settings, catalog, _, _ = audited
    silver, gold, version = _roots(audited, tmp_path)
    (silver / "toy-set" / version / "silver/manifest.parquet").write_bytes(b"unqualified")
    with pytest.raises(ValueError, match="Silver checksum"):
        run_gold("toy-set", catalog, settings, silver, version, gold, SplitConfig())
    assert not gold.exists()


def test_gold_interruption_retry_and_immutable_reuse(audited, tmp_path, monkeypatch):
    settings, catalog, _, _ = audited
    silver, gold, version = _roots(audited, tmp_path)
    with monkeypatch.context() as patch:
        def interrupted(*_args):
            raise OSError("simulated publication interruption")

        patch.setattr(pipeline.os, "rename", interrupted)
        with pytest.raises(OSError, match="simulated"):
            run_gold("toy-set", catalog, settings, silver, version, gold, SplitConfig())
    assert not list((gold / "toy-set").iterdir())
    result = run_gold("toy-set", catalog, settings, silver, version, gold, SplitConfig())
    assert result["publication"] == "published"
    assert result["counts"] == {"train": 2, "validation": 1, "test": 4, "test-primary": 2}
    target = gold / "toy-set" / result["gold_version"]
    initial = (target / "publication.json").read_bytes()
    previous = json.loads((target / "checksums.json").read_bytes())
    again = run_gold("toy-set", catalog, settings, silver, version, gold, SplitConfig())
    assert again["publication"] == "reused"
    assert (target / "publication.json").read_bytes() == initial
    assert {name: sha256_file(target / name) for name in previous} == previous
