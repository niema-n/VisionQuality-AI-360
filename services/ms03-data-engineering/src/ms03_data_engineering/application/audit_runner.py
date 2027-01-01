"""Write use case: run the audit engine for a catalogued dataset (CLI only; no HTTP trigger yet)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ms03_data_engineering.configuration.settings import Settings
from ms03_data_engineering.dataset_audit import AuditConfig, audit_dataset, write_outputs, write_run_metadata
from ms03_data_engineering.domain.errors import DatasetNotFoundError
from ms03_data_engineering.domain.models import DatasetEntry, is_valid_dataset_id
from ms03_data_engineering.infrastructure.paths import resolve_confined


@dataclass(frozen=True)
class AuditRun:
    dataset_id: str
    decision: str
    output_dir: Path
    demo_training_checked: bool
    summary: dict


def run_catalogued_audit(dataset_id: str, catalog: dict[str, DatasetEntry], settings: Settings) -> AuditRun:
    if not is_valid_dataset_id(dataset_id) or dataset_id not in catalog:
        raise DatasetNotFoundError("dataset is not in the authorised catalogue", dataset_id)
    entry = catalog[dataset_id]
    dataset_root = resolve_confined(settings.datasets_root, entry.dataset_dir)
    config = AuditConfig.from_file(resolve_confined(settings.config_dir, entry.audit_config))
    if (config.dataset_name, config.product_category) != (entry.dataset_name, entry.product_category):
        raise ValueError("audit configuration does not match the catalogue entry")
    demo_dir = None
    if entry.demo_training_dir and settings.evidence_root is not None:
        candidate = resolve_confined(settings.evidence_root, entry.demo_training_dir)
        demo_dir = candidate if candidate.is_dir() else None  # absent evidence => traceability "unknown"
    output_dir = resolve_confined(settings.reports_root, dataset_id)
    if output_dir.is_relative_to(dataset_root.resolve()):
        raise ValueError("the reports directory must be outside the dataset root")
    started = datetime.now(UTC)
    result = audit_dataset(dataset_root, config, demo_dir)
    hashes = write_outputs(result, output_dir)
    write_run_metadata(output_dir, result, dataset_root.name, started, hashes,
                       {"dataset_id": dataset_id, "demo_training_checked": demo_dir is not None})
    return AuditRun(dataset_id, result.quality["decision"], output_dir, demo_dir is not None, result.quality["summary"])
