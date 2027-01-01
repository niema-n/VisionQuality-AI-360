"""Build an immutable Gold release from a qualified Silver publication."""

import json
import re
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
import pandera.pandas as pa
from pandera.errors import SchemaErrors

from ms03_data_engineering.application.pipeline import (
    canonical_json,
    content_digest,
    publish_version,
    verify_source_integrity,
    write_version_metadata,
)
from ms03_data_engineering.application.pipeline_quality import (
    FILE_SCHEMA,
    SCHEMA_VERSION,
    image_schema,
    validate_manifests,
)
from ms03_data_engineering.application.scientific_splits import (
    DETECTION,
    ScientificConflict,
    SplitConfig,
    assign_splits,
    scan_duplicates,
)
from ms03_data_engineering.configuration.settings import Settings
from ms03_data_engineering.dataset_audit import MANIFEST_COLUMNS, AuditConfig, sha256_file
from ms03_data_engineering.domain.models import DatasetEntry, is_valid_dataset_id
from ms03_data_engineering.infrastructure.paths import resolve_confined

GOLD_SCHEMA = "1.0"
SILVER_FILES = {"bronze/files.parquet", "bronze/manifest.parquet", "silver/manifest.parquet", "provenance.json", "quality.json"}


def load_silver_release(
    directory: Path, version: str, entry: DatasetEntry, config_digest: str,
) -> tuple[dict, str, pd.DataFrame, pd.DataFrame]:
    """Read a qualified Bronze/Silver bundle and verify its identity and checksums."""
    checksums = resolve_confined(directory, "checksums.json")
    checksum_bytes = checksums.read_bytes()
    expected = json.loads(checksum_bytes)
    if set(expected) != SILVER_FILES:
        raise ValueError("Silver artifact list does not match schema 1.0")
    for name, digest in expected.items():
        if sha256_file(resolve_confined(directory, name)) != digest:
            raise ValueError(f"Silver checksum mismatch for {name}")
    provenance = json.loads(resolve_confined(directory, "provenance.json").read_bytes())
    stored_version = provenance.pop("dataset_version")
    archive = asdict(entry.source_archive) if entry.source_archive is not None else None
    if (stored_version != version or content_digest(canonical_json(provenance)) != version
            or provenance.get("source_archive") != archive
            or any(provenance[key] != value for key, value in {
                "dataset_id": entry.dataset_id, "dataset_dir": entry.dataset_dir, "license": entry.license,
                "pipeline_schema": SCHEMA_VERSION, "audit_config_sha256": config_digest,
            }.items())):
        raise ValueError("Silver provenance is incompatible with the catalogue or requested version")
    quality = json.loads(resolve_confined(directory, "quality.json").read_bytes())
    if (quality["decision"] != "PASS" or quality["schema_version"] != SCHEMA_VERSION or quality["quarantined"] != 0
            or any(issue["severity"] == "error" for issue in quality["issues"])):
        raise ValueError("Silver is not a qualified publication")
    bronze = pd.read_parquet(resolve_confined(directory, "bronze/manifest.parquet"))
    images = pd.read_parquet(resolve_confined(directory, "silver/manifest.parquet"))
    file_rows = pd.read_parquet(resolve_confined(directory, "bronze/files.parquet"))
    for column in ("relative_mask_path", "mask_sha256"):
        bronze[column] = bronze[column].mask(bronze[column].eq(""))
    try:
        pd.testing.assert_frame_equal(bronze, images)
    except AssertionError as exc:
        raise ValueError("Silver rows differ from qualified Bronze rows") from exc
    for frame in (images, file_rows):
        for key, expected_value in {
            "dataset_id": entry.dataset_id, "dataset_version": version,
            "source_dataset_dir": entry.dataset_dir, "license": entry.license,
        }.items():
            if frame.empty or frame[key].isna().any() or not frame[key].eq(expected_value).all():
                raise ValueError(f"Silver rows have inconsistent {key}")
    files = file_rows[list(FILE_SCHEMA.columns)]
    if (len(images), int(files.file_kind.eq("mask").sum()), len(files)) != (
        quality["images"], quality["masks"], quality["source_files"],
    ):
        raise ValueError("Silver inventory counts differ from its quality report")
    return provenance, content_digest(checksum_bytes), images, files


def gold_schema(config: AuditConfig, split: str) -> pa.DataFrameSchema:
    """Version 1.0 of the Gold manifest schema for a declared scientific split."""
    return image_schema(config).update_columns({
        "relative_mask_path": {"nullable": True}, "mask_sha256": {"nullable": True},
        "original_split": {"checks": pa.Check.eq("test" if split == "test" else "train")},
        **({"label": {"checks": pa.Check.eq("normal")}} if split != "test" else {}),
    }).add_columns({
        "dataset_id": pa.Column(str),
        "dataset_version": pa.Column(str),
        "source_dataset_dir": pa.Column(str),
        "license": pa.Column(str),
        "mask_width": pa.Column("Int32", pa.Check.gt(0), nullable=True),
        "mask_height": pa.Column("Int32", pa.Check.gt(0), nullable=True),
        "mask_channels": pa.Column("Int8", pa.Check.eq(1), nullable=True),
        "mask_file_size_bytes": pa.Column("Int64", pa.Check.gt(0), nullable=True),
        "duplicate_group": pa.Column(str),
        "scientific_split": pa.Column(str, pa.Check.eq(split)),
        "primary_exclusion": pa.Column(str, pa.Check.isin(["", "known_or_possible_exposure", "confirmed_group_exposure"])),
        "gold_version": pa.Column(str),
    })


def _distribution(manifest: pd.DataFrame) -> dict:
    return {
        "images": len(manifest),
        "masks": int(manifest.relative_mask_path.notna().sum()),
        "labels": manifest.label.value_counts().sort_index().to_dict(),
        "defects": manifest.defect_type.value_counts().sort_index().to_dict(),
        "historical_status": manifest.demo_training_status.value_counts().sort_index().to_dict(),
        "previously_seen_demo": int(manifest.previously_seen_demo.sum()),
        "used_in_demo_training": int(manifest.used_in_demo_training.sum()),
    }


def run_gold(
    dataset_id: str, catalog: dict[str, DatasetEntry], settings: Settings, silver_root: Path,
    silver_version: str, output: Path, split_config: SplitConfig,
) -> dict:
    """Validate Silver and source integrity before publishing disjoint manifests."""
    if not is_valid_dataset_id(dataset_id) or dataset_id not in catalog or not re.fullmatch(r"[0-9a-f]{64}", silver_version):
        raise ValueError("expected a catalogue dataset and full Silver version")
    entry = catalog[dataset_id]
    source = resolve_confined(settings.datasets_root, entry.dataset_dir)
    silver = resolve_confined(silver_root, f"{dataset_id}/{silver_version}")
    output = output.resolve()
    if any(output.is_relative_to(root.resolve()) or root.resolve().is_relative_to(output)
           for root in (settings.datasets_root, settings.reports_root, silver_root)):
        raise ValueError("Gold output must be separate from dataset, report and Silver roots")
    config_path = resolve_confined(settings.config_dir, entry.audit_config)
    config = AuditConfig.from_file(config_path)
    provenance, checksum_digest, images, files = load_silver_release(silver, silver_version, entry, sha256_file(config_path))
    audit_columns = images[MANIFEST_COLUMNS].copy()
    for column in ("relative_mask_path", "mask_sha256"):
        audit_columns[column] = audit_columns[column].fillna("")
    verify_source_integrity(source, files)
    issues = validate_manifests(audit_columns, files, config, source)
    if issues:
        raise ValueError(f"Silver fails Gold input validation: {canonical_json([asdict(issue) for issue in issues]).decode().strip()}")
    images, leakage = assign_splits(images, scan_duplicates(images, source), split_config)
    identity = {
        "gold_schema": GOLD_SCHEMA, "dataset_id": dataset_id, "silver_version": silver_version,
        "silver_checksums_sha256": checksum_digest, "split_config": asdict(split_config), "detection": DETECTION,
    }
    version = content_digest(canonical_json(identity))
    images["gold_version"] = version
    manifests = {split: images.loc[images.scientific_split.eq(split)] for split in ("train", "validation", "test")}
    manifests["test-primary"] = manifests["test"].loc[manifests["test"].primary_exclusion.eq("")]
    for name, frame in manifests.items():
        try:
            gold_schema(config, "test" if name == "test-primary" else name).validate(frame, lazy=True)
        except SchemaErrors as exc:
            raise ValueError(f"Gold manifest {name} fails schema {GOLD_SCHEMA}") from exc
    distribution = {name: _distribution(frame) for name, frame in manifests.items()}
    excluded = manifests["test"].loc[manifests["test"].primary_exclusion.ne("")]
    leakage["primary_exclusions"] = excluded[
        ["image_id", "relative_image_path", "primary_exclusion", "previously_seen_demo",
         "used_in_demo_training", "demo_training_status"]
    ].to_dict("records")
    leakage["primary_policy"] = "no known or possible recorded exposure in the confirmed group"
    leakage["primary_blindness_demonstrated"] = False
    leakage["official_test_preserved"] = len(manifests["test"]) == int(images.original_split.eq("test").sum())
    if manifests["test-primary"].empty:
        raise ScientificConflict("no primary test images remain after exposure filtering", leakage)
    parent = resolve_confined(output, dataset_id)
    parent.mkdir(parents=True, exist_ok=True)
    target = resolve_confined(parent, version)
    with TemporaryDirectory(prefix=".staging-", dir=parent) as temp:
        staged = Path(temp)
        for name, frame in manifests.items():
            filename = "test-official" if name == "test" else name
            frame.to_parquet(staged / f"{filename}.parquet", index=False)
        (staged / "provenance.json").write_bytes(canonical_json({"gold_version": version, **identity, "silver": provenance}))
        (staged / "distribution.json").write_bytes(canonical_json(distribution))
        (staged / "leakage.json").write_bytes(canonical_json(leakage))
        checksums = write_version_metadata(staged)
        verify_source_integrity(source, files)
        status = publish_version(staged, target, checksums)
    return {"publication": status, "gold_version": version, "silver_version": silver_version,
            "counts": {name: report["images"] for name, report in distribution.items()},
            "masks": int(files.file_kind.eq("mask").sum()), "excluded": leakage["primary_exclusions"]}
