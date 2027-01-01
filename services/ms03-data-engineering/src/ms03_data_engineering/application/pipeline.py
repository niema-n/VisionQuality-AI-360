"""Publish Bronze and Silver together from a verified catalogue audit."""

import csv
import hashlib
import io
import json
import os
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from ms03_data_engineering.application.pipeline_quality import SCHEMA_VERSION, PipelineRejected, QualityIssue, validate_manifests
from ms03_data_engineering.configuration.settings import Settings
from ms03_data_engineering.dataset_audit import SCHEMA_VERSION as AUDIT_SCHEMA
from ms03_data_engineering.dataset_audit import AuditConfig, confined_files, sha256_file
from ms03_data_engineering.domain.models import DatasetEntry, is_valid_dataset_id
from ms03_data_engineering.infrastructure.paths import resolve_confined


def content_digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_json(data: object) -> bytes:
    return (json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()


def _reject(code: str, field: str, row: str | None = None) -> None:
    raise PipelineRejected([QualityIssue("error", code, field, row)])


def _audit_input(directory: Path, entry: DatasetEntry) -> tuple[pd.DataFrame, pd.DataFrame, dict, dict]:
    metadata = json.loads(resolve_confined(directory, "audit_run_metadata.json").read_bytes())
    if (metadata["schema_version"], metadata.get("dataset_id"), metadata.get("dataset_root_name")) != (
        AUDIT_SCHEMA, entry.dataset_id, Path(entry.dataset_dir).name,
    ):
        _reject("audit_identity", "audit_run_metadata")
    payloads: dict[str, bytes] = {}
    for name in ("dataset_inventory.parquet", "dataset_sha256.csv", "dataset_quality_report.json"):
        data = resolve_confined(directory, name).read_bytes()
        if content_digest(data) != metadata["output_sha256"].get(name):
            _reject("audit_checksum", name)
        payloads[name] = data
    quality = json.loads(payloads["dataset_quality_report.json"])
    if (quality["schema_version"], quality["dataset_name"], quality["product_category"]) != (
        AUDIT_SCHEMA, entry.dataset_name, entry.product_category,
    ):
        _reject("audit_identity", "dataset_quality_report.json")
    inventory = pd.read_parquet(io.BytesIO(payloads["dataset_inventory.parquet"]))
    files = pd.read_csv(
        io.BytesIO(payloads["dataset_sha256.csv"]),
        dtype={"relative_path": str, "file_kind": str, "sha256": str, "file_size_bytes": "int64"},
        keep_default_na=False,
    )
    # Refuse duplicate or unexpected CSV headers, including headers pandas would mangle.
    headers = next(csv.reader(io.StringIO(payloads["dataset_sha256.csv"].decode("utf-8"))))
    if headers != ["relative_path", "file_kind", "sha256", "file_size_bytes"]:
        _reject("inventory_header", "dataset_sha256.csv")
    return inventory, files, quality, metadata


def verify_source_integrity(source: Path, files: pd.DataFrame) -> None:
    """Verify that every source file matches the audited inventory."""
    actual, rejected = confined_files(source)
    expected = {row.relative_path: (row.file_size_bytes, row.sha256) for row in files.itertuples()}
    if rejected or {path.relative_to(source).as_posix() for path in actual} != set(expected):
        _reject("source_file_set_changed", "relative_path")
    for item in actual:
        relative = item.relative_to(source).as_posix()
        path = resolve_confined(source, relative)
        if (path.stat().st_size, sha256_file(path)) != expected[relative]:
            _reject("source_checksum", "sha256", relative)


def publish_version(staged: Path, target: Path, expected: dict[str, str]) -> str:
    """Expose the complete staged version or verify an immutable existing version."""
    if not target.exists():
        try:
            os.rename(staged, target)
            return "published"
        except OSError:
            if not target.is_dir():
                raise
    # A concurrent winner follows the same verification path as a rerun.
    actual, rejected = confined_files(target)
    if rejected or {path.relative_to(target).as_posix() for path in actual} != {*expected, "publication.json"}:
        _reject("published_file_set_mismatch", "publication")
    for name, digest in expected.items():
        path = resolve_confined(target, name)
        if not path.is_file() or sha256_file(path) != digest:
            _reject("published_artifact_mismatch", name)
    return "reused"


def write_version_metadata(staged: Path) -> dict[str, str]:
    """Record deterministic file checksums and a separate publication timestamp."""
    hashes = {path.relative_to(staged).as_posix(): sha256_file(path) for path in sorted(staged.rglob("*")) if path.is_file()}
    (staged / "checksums.json").write_bytes(canonical_json(hashes))
    hashes["checksums.json"] = sha256_file(staged / "checksums.json")
    (staged / "publication.json").write_bytes(canonical_json({"published_utc": datetime.now(UTC).isoformat()}))
    return hashes


def run_pipeline(dataset_id: str, catalog: dict[str, DatasetEntry], settings: Settings, output: Path) -> dict:
    """Verify audit and source integrity, then publish an immutable version directory."""
    if not is_valid_dataset_id(dataset_id) or dataset_id not in catalog:
        raise ValueError("dataset is not in the authorised catalogue")
    entry = catalog[dataset_id]
    source = resolve_confined(settings.datasets_root, entry.dataset_dir)
    reports = resolve_confined(settings.reports_root, dataset_id)
    output = output.resolve()
    if any(output.is_relative_to(root.resolve()) or root.resolve().is_relative_to(output)
           for root in (settings.datasets_root, settings.reports_root)):
        raise ValueError("pipeline output must be separate from the dataset and report roots")
    config_path = resolve_confined(settings.config_dir, entry.audit_config)
    config_digest = sha256_file(config_path)
    config = AuditConfig.from_file(config_path)
    if sha256_file(config_path) != config_digest or (config.dataset_name, config.product_category) != (
        entry.dataset_name, entry.product_category,
    ):
        _reject("audit_configuration", "catalogue")
    if not entry.license:
        _reject("missing_license", "catalogue")
    images, files, quality, metadata = _audit_input(reports, entry)
    issues = [
        QualityIssue(item["severity"], item["code"], "audit", item["relative_path"]) for item in quality["issues"]
    ]
    if quality["decision"] != "PASS" or metadata["decision"] != "PASS" or any(i.severity == "error" for i in issues):
        raise PipelineRejected([QualityIssue("error", "audit_failed", "audit"), *issues])
    verify_source_integrity(source, files)
    errors = validate_manifests(images, files, config, source)
    if errors:
        raise PipelineRejected([*issues, *errors])

    provenance = {
        "dataset_id": dataset_id, "dataset_dir": entry.dataset_dir, "license": entry.license,
        "audit_schema": AUDIT_SCHEMA, "pipeline_schema": SCHEMA_VERSION, "audit_config_sha256": config_digest,
        "audit_inputs": {name: metadata["output_sha256"][name] for name in (
            "dataset_inventory.parquet", "dataset_sha256.csv", "dataset_quality_report.json",
        )},
    }
    if entry.source_archive is not None:
        provenance["source_archive"] = asdict(entry.source_archive)
    version = content_digest(canonical_json(provenance))
    common = {"dataset_id": dataset_id, "dataset_version": version, "source_dataset_dir": entry.dataset_dir, "license": entry.license}
    bronze = images.sort_values("image_id").assign(**common)
    files = files.sort_values("relative_path")
    has_mask = bronze["relative_mask_path"].ne("")
    bronze["mask_width"] = bronze["width"].astype("Int32").where(has_mask)
    bronze["mask_height"] = bronze["height"].astype("Int32").where(has_mask)
    bronze["mask_channels"] = pd.Series(1, index=bronze.index, dtype="Int8").where(has_mask)
    mask_sizes = files.set_index("relative_path")["file_size_bytes"].astype("Int64")
    bronze["mask_file_size_bytes"] = bronze["relative_mask_path"].map(mask_sizes)
    silver = bronze.copy()
    for column in ("relative_mask_path", "mask_sha256"):
        silver[column] = silver[column].mask(silver[column].eq(""))
    quality_summary = {
        "decision": "PASS", "schema_version": SCHEMA_VERSION, "issues": [asdict(i) for i in issues],
        "images": len(bronze), "masks": int(files["file_kind"].eq("mask").sum()), "source_files": len(files),
        "quarantined": 0,
    }

    parent = resolve_confined(output, dataset_id)
    parent.mkdir(parents=True, exist_ok=True)
    target = resolve_confined(parent, version)
    with TemporaryDirectory(prefix=".staging-", dir=parent) as temp:
        staged = Path(temp)
        for layer in ("bronze", "silver"):
            (staged / layer).mkdir()
        bronze.to_parquet(staged / "bronze/manifest.parquet", index=False)
        files.assign(**common).to_parquet(staged / "bronze/files.parquet", index=False)
        silver.to_parquet(staged / "silver/manifest.parquet", index=False)
        (staged / "provenance.json").write_bytes(canonical_json({"dataset_version": version, **provenance}))
        (staged / "quality.json").write_bytes(canonical_json(quality_summary))
        hashes = write_version_metadata(staged)
        verify_source_integrity(source, files)
        status = publish_version(staged, target, hashes)
    return {"publication": status, "dataset_version": version, **quality_summary}
