"""Use the existing miniature audit fixtures to exercise the catalogue pipeline."""

import json
import shutil
from dataclasses import replace

import pandas as pd
import pytest

from ms03_data_engineering.application import pipeline
from ms03_data_engineering.application.audit_runner import run_catalogued_audit
from ms03_data_engineering.application.gold import load_silver_release
from ms03_data_engineering.application.pipeline_quality import PipelineRejected, validate_manifests
from ms03_data_engineering.configuration.settings import Settings
from ms03_data_engineering.dataset_audit import AuditConfig, sha256_file
from ms03_data_engineering.domain.models import DatasetArchive
from ms03_data_engineering.infrastructure.catalog import load_catalog


@pytest.fixture
def audited(tmp_path, make_dataset, config_file):
    source = make_dataset()
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    shutil.copyfile(config_file, config_dir / "toy.json")
    (config_dir / "catalog.json").write_text(json.dumps({"schema_version": "1.0", "datasets": [
        {"dataset_id": "toy-set", "dataset_name": "toyset", "product_category": "widget", "dataset_dir": "toy",
         "audit_config": "toy.json", "license": "CC BY-NC-SA 4.0"},
    ]}), encoding="utf-8")
    settings = Settings(_env_file=None, config_dir=config_dir, datasets_root=tmp_path, reports_root=tmp_path / "reports")
    catalog = load_catalog(config_dir, "catalog.json")
    audit = run_catalogued_audit("toy-set", catalog, settings)
    assert audit.decision == "PASS"
    return settings, catalog, audit.output_dir, source


@pytest.mark.parametrize(
    ("fault", "field"),
    [
        ("missing", "label"), ("duplicate", "image_id"), ("type", "width"),
        ("label", "label"), ("path", "relative_image_path"), ("mask", "relative_mask_path"),
        ("area", "defect_area_ratio"),
    ],
)
def test_negative_manifest(audited, fault, field):
    settings, _, report, source = audited
    images = pd.read_parquet(report / "dataset_inventory.parquet")
    files = pd.read_csv(report / "dataset_sha256.csv")
    anomalous = images.index[images.label == "anomalous"][0]
    if fault == "missing":
        images = images.drop(columns=field)
    elif fault == "duplicate":
        images.loc[1, field] = images.loc[0, field]
    elif fault == "type":
        images[field] = images[field].astype(str)
    elif fault == "label":
        images.loc[0, field] = "unexpected"
    elif fault == "path":
        images.loc[0, field] = "../outside.png"
    elif fault == "mask":
        images.loc[anomalous, field] = images.loc[anomalous, field].replace("000", "bad")
    else:
        images.loc[anomalous, field] = 0.0
    config = AuditConfig.from_file(settings.config_dir / "toy.json")
    issues = validate_manifests(images, files, config, source)
    assert any(issue.severity == "error" and issue.field == field for issue in issues)


def test_publication_is_idempotent_and_preserves_exposure(audited, tmp_path):
    settings, catalog, report, _ = audited
    output = tmp_path.parent / f"{tmp_path.name}-output"
    first = pipeline.run_pipeline("toy-set", catalog, settings, output)
    version = output / "toy-set" / first["dataset_version"]
    before = {p.relative_to(version): sha256_file(p) for p in version.rglob("*") if p.is_file()}
    second = pipeline.run_pipeline("toy-set", catalog, settings, output)
    assert (first["publication"], second["publication"], second["images"], second["masks"]) == ("published", "reused", 7, 2)
    assert first["dataset_version"] == second["dataset_version"]
    assert before == {p.relative_to(version): sha256_file(p) for p in version.rglob("*") if p.is_file()}
    original = pd.read_parquet(report / "dataset_inventory.parquet").set_index("image_id").sort_index()
    silver = pd.read_parquet(version / "silver/manifest.parquet").set_index("image_id").sort_index()
    columns = ["previously_seen_demo", "used_in_demo_training", "demo_training_status"]
    pd.testing.assert_frame_equal(original[columns], silver[columns])
    assert silver["relative_mask_path"].isna().sum() == 5
    (version / "silver/manifest.parquet").write_bytes(b"corrupted")
    with pytest.raises(PipelineRejected, match="quality checks"):
        pipeline.run_pipeline("toy-set", catalog, settings, output)


def test_changed_source_or_audit_is_blocked(audited, tmp_path):
    settings, catalog, report, source = audited
    destination = tmp_path.parent / f"{tmp_path.name}-output"
    (source / "license.txt").write_text("changed", encoding="utf-8")
    with pytest.raises(PipelineRejected) as failure:
        pipeline.run_pipeline("toy-set", catalog, settings, destination)
    assert failure.value.issues[0].code == "source_checksum"
    (report / "dataset_inventory.parquet").write_bytes(b"changed")
    with pytest.raises(PipelineRejected) as failure:
        pipeline.run_pipeline("toy-set", catalog, settings, destination)
    assert failure.value.issues[0].code == "audit_checksum"
    assert not destination.exists()


def test_archive_provenance_is_bound_to_the_silver_version(audited, tmp_path):
    settings, catalog, _, _ = audited
    key = "toy-set"
    original = catalog[key]
    archive = DatasetArchive("https://example.test/widget.tar.xz", "a" * 64, 123)
    updated = replace(original, source_archive=archive)
    output = tmp_path.parent / f"{tmp_path.name}-output"
    old_version = pipeline.run_pipeline(key, catalog, settings, output)["dataset_version"]
    version = pipeline.run_pipeline(key, {key: updated}, settings, output)["dataset_version"]
    assert old_version != version
    config_digest = sha256_file(settings.config_dir / "toy.json")
    provenance, *_ = load_silver_release(output / key / version, version, updated, config_digest)
    assert provenance["source_archive"] == {"url": archive.url, "sha256": archive.sha256, "size_bytes": archive.size_bytes}
    with pytest.raises(ValueError, match="Silver provenance"):
        load_silver_release(output / key / version, version, original, config_digest)


def test_interruption_preserves_safe_retry(audited, tmp_path, monkeypatch):
    settings, catalog, _, _ = audited
    destination = tmp_path.parent / f"{tmp_path.name}-output"
    with monkeypatch.context() as patch:
        def interrupted(*_args):
            raise OSError("simulated failure before rename")

        patch.setattr(pipeline.os, "rename", interrupted)
        with pytest.raises(OSError, match="simulated failure"):
            pipeline.run_pipeline("toy-set", catalog, settings, destination)
    assert not list((destination / "toy-set").iterdir())
    assert pipeline.run_pipeline("toy-set", catalog, settings, destination)["publication"] == "published"
