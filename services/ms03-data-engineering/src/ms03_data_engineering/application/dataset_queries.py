"""Read use cases: list catalogued datasets and serve their stored audit reports."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ValidationError

from ms03_data_engineering.domain.errors import DatasetNotFoundError, ReportUnreadableError
from ms03_data_engineering.domain.models import SUPPORTED_REPORT_SCHEMAS, DatasetEntry, ReportKind, is_valid_dataset_id
from ms03_data_engineering.infrastructure.report_repository import FileReportRepository
from ms03_data_engineering.schemas.api import (
    DatasetList,
    DatasetProfile,
    DatasetSummary,
    QualityReport,
    ReportAvailability,
)


class DatasetQueryService:
    def __init__(self, catalog: dict[str, DatasetEntry], reports: FileReportRepository) -> None:
        self.catalog = catalog
        self.reports = reports

    def _entry(self, dataset_id: str) -> DatasetEntry:
        if not is_valid_dataset_id(dataset_id) or dataset_id not in self.catalog:
            raise DatasetNotFoundError("dataset is not in the authorised catalogue", dataset_id)
        return self.catalog[dataset_id]

    def list_datasets(self) -> DatasetList:
        items = [
            DatasetSummary(
                dataset_id=e.dataset_id, dataset_name=e.dataset_name, product_category=e.product_category,
                description=e.description, license=e.license,
                reports=ReportAvailability(
                    profile=self.reports.exists(e.dataset_id, ReportKind.PROFILE),
                    quality=self.reports.exists(e.dataset_id, ReportKind.QUALITY),
                ),
            )
            for e in sorted(self.catalog.values(), key=lambda e: e.dataset_id)
        ]
        return DatasetList(count=len(items), datasets=items)

    def _load(self, dataset_id: str, kind: ReportKind, model: type[BaseModel]) -> Any:
        entry = self._entry(dataset_id)
        raw = self.reports.read(dataset_id, kind)
        if raw.get("schema_version") not in SUPPORTED_REPORT_SCHEMAS:
            raise ReportUnreadableError(f"unsupported report schema_version {raw.get('schema_version')!r}", dataset_id)
        if (raw.get("dataset_name"), raw.get("product_category")) != (entry.dataset_name, entry.product_category):
            raise ReportUnreadableError(f"{kind.value} does not belong to this dataset", dataset_id)
        try:
            return model.model_validate(raw)
        except ValidationError as exc:
            raise ReportUnreadableError(f"{kind.value} violates its schema ({exc.error_count()} errors)", dataset_id) from exc

    def get_profile(self, dataset_id: str) -> DatasetProfile:
        return self._load(dataset_id, ReportKind.PROFILE, DatasetProfile)

    def get_quality(self, dataset_id: str) -> QualityReport:
        return self._load(dataset_id, ReportKind.QUALITY, QualityReport)
