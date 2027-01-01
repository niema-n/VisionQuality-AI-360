"""Dataset catalogue loader: the only source of authorised dataset identifiers."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import ValidationError

from ms03_data_engineering.domain.errors import CatalogError, UnsafePathError
from ms03_data_engineering.domain.models import DatasetArchive, DatasetEntry
from ms03_data_engineering.infrastructure.paths import check_relative, resolve_confined
from ms03_data_engineering.schemas.catalog import CatalogFile


def load_catalog(config_dir: Path, catalog_file: str) -> dict[str, DatasetEntry]:
    try:
        path = resolve_confined(config_dir, catalog_file)
        data = CatalogFile.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError, ValidationError, UnsafePathError) as exc:
        raise CatalogError(f"cannot load catalogue: {type(exc).__name__}: {exc}") from exc
    entries: dict[str, DatasetEntry] = {}
    for item in data.datasets:
        if item.dataset_id in entries:
            raise CatalogError(f"duplicate dataset_id in catalogue: {item.dataset_id}")
        try:
            for rel in (item.dataset_dir, item.audit_config, item.demo_training_dir):
                if rel is not None:
                    check_relative(rel)
        except UnsafePathError as exc:
            raise CatalogError(f"{item.dataset_id}: {exc.message}") from exc
        source = DatasetArchive(**item.source_archive.model_dump()) if item.source_archive is not None else None
        entries[item.dataset_id] = DatasetEntry(**item.model_dump(exclude={"source_archive"}), source_archive=source)
    return entries
