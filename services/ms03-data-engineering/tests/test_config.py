"""Unit tests of the configuration layer: settings, catalogue and shipped configuration files."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ms03_data_engineering.configuration.settings import Settings
from ms03_data_engineering.dataset_audit import AuditConfig
from ms03_data_engineering.domain.errors import CatalogError
from ms03_data_engineering.infrastructure.catalog import load_catalog

SERVICE_DIR = Path(__file__).resolve().parents[1]
CONFIG_DIR = SERVICE_DIR / "config"


def write_catalog(tmp_path: Path, datasets: list[dict], **extra) -> Path:
    (tmp_path / "catalog.json").write_text(json.dumps({"schema_version": "1.0", "datasets": datasets, **extra}),
                                           encoding="utf-8")
    return tmp_path


def entry(**overrides) -> dict:
    base = {"dataset_id": "toy-set", "dataset_name": "toyset", "product_category": "widget",
            "dataset_dir": "toy", "audit_config": "cfg.json"}
    return {**base, **overrides}


@pytest.mark.parametrize(("category", "images", "masks"), [
    ("bottle", 292, 63), ("metal_nut", 335, 93), ("screw", 480, 119),
])
def test_shipped_catalog_and_audit_configs_are_valid(category, images, masks):
    catalog = load_catalog(CONFIG_DIR, "catalog.json")
    assert set(catalog) == {"mvtec_ad-bottle", "mvtec_ad-metal_nut", "mvtec_ad-screw", "synthetic-disc"}
    assert {entry.dataset_dir for entry in catalog.values()} == {"bottle", "metal_nut", "screw", "synthetic-disc"}
    dataset = catalog[f"mvtec_ad-{category}"]
    config = AuditConfig.from_file(CONFIG_DIR / dataset.audit_config)
    assert (config.dataset_name, config.product_category, dataset.dataset_dir) == (dataset.dataset_name, category, category)
    assert sum(v for k, v in config.expected_counts.items() if k != "ground_truth") == images
    assert config.expected_counts["ground_truth"] == masks
    assert config.license_required and config.allowed_train_defect_types == ["good"]
    if category != "bottle":
        assert dataset.source_archive is not None and dataset.source_archive.url.endswith(f"/{category}.tar.xz")
        assert dataset.demo_training_dir is None and not config.previously_seen_demo


def test_synthetic_catalogue_entry_is_explicitly_synthetic_and_cc0():
    entry = load_catalog(CONFIG_DIR, "catalog.json")["synthetic-disc"]
    config = AuditConfig.from_file(CONFIG_DIR / entry.audit_config)
    assert entry.license == "CC0-1.0" and "Synthetic" in entry.description and "Not a real product" in entry.description
    assert entry.source_archive is None and entry.dataset_name == "vq360_synthetic"
    assert sum(v for k, v in config.expected_counts.items() if k != "ground_truth") == 60
    assert config.expected_counts["ground_truth"] == 10 and config.license_required


def test_unknown_audit_config_key_rejected(tmp_path):
    path = tmp_path / "c.json"
    path.write_text(json.dumps({"dataset_name": "a", "product_category": "b", "typo_key": 1}), encoding="utf-8")
    with pytest.raises(ValueError, match="typo_key"):
        AuditConfig.from_file(path)


@pytest.mark.parametrize(
    "bad",
    [
        entry(dataset_id="UPPER"),
        entry(dataset_id="../etc"),
        entry(dataset_dir="/abs/path"),
        entry(dataset_dir="../outside"),
        entry(dataset_dir="C:/Users/x"),
        entry(audit_config="..\\cfg.json"),
        entry(demo_training_dir="/evidence"),
        entry(unexpected_field="x"),
    ],
    ids=["upper_id", "traversal_id", "abs_dir", "parent_dir", "drive_dir", "backslash_cfg", "abs_demo", "extra"],
)
def test_invalid_catalog_entries_rejected(tmp_path, bad):
    with pytest.raises(CatalogError):
        load_catalog(write_catalog(tmp_path, [bad]), "catalog.json")


def test_duplicate_dataset_ids_rejected(tmp_path):
    with pytest.raises(CatalogError, match="duplicate"):
        load_catalog(write_catalog(tmp_path, [entry(), entry()]), "catalog.json")


def test_catalog_archive_rejects_credentials_in_source_url(tmp_path):
    source = {"url": "https://name:secret@example.test/file", "sha256": "a" * 64, "size_bytes": 123}
    with pytest.raises(CatalogError, match="public HTTPS"):
        load_catalog(write_catalog(tmp_path, [entry(source_archive=source)]), "catalog.json")


def test_catalog_file_must_be_confined(tmp_path):
    with pytest.raises(CatalogError):
        load_catalog(tmp_path, "../catalog.json")
    with pytest.raises(CatalogError):
        load_catalog(tmp_path, "missing.json")


def test_settings_from_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("MS03_REPORTS_ROOT", str(tmp_path))
    monkeypatch.setenv("MS03_LOG_LEVEL", "debug")
    settings = Settings(_env_file=None)
    assert settings.reports_root == tmp_path and settings.log_level == "debug"
    assert settings.evidence_root is None and settings.catalog_file == "catalog.json"
    monkeypatch.setenv("MS03_LOG_LEVEL", "verbose")
    with pytest.raises(ValueError):
        Settings(_env_file=None)
