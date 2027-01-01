"""Read-only access to the audit reports produced by the CLI (never recomputed on request)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ms03_data_engineering.domain.errors import ReportNotFoundError, ReportUnreadableError
from ms03_data_engineering.domain.models import ReportKind
from ms03_data_engineering.infrastructure.paths import resolve_confined


class FileReportRepository:
    def __init__(self, reports_root: Path, max_bytes: int) -> None:
        self.reports_root = reports_root
        self.max_bytes = max_bytes

    def path_for(self, dataset_id: str, kind: ReportKind) -> Path:
        return resolve_confined(self.reports_root, f"{dataset_id}/{kind.value}")

    def exists(self, dataset_id: str, kind: ReportKind) -> bool:
        return self.path_for(dataset_id, kind).is_file()

    def read(self, dataset_id: str, kind: ReportKind) -> dict[str, Any]:
        path = self.path_for(dataset_id, kind)
        if not path.is_file():
            raise ReportNotFoundError(f"no {kind.value} for this dataset; run the audit first", dataset_id)
        if path.stat().st_size > self.max_bytes:
            raise ReportUnreadableError(f"{kind.value} exceeds {self.max_bytes} bytes", dataset_id)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ReportUnreadableError(f"{kind.value} is not valid JSON: {type(exc).__name__}", dataset_id) from exc
        if not isinstance(data, dict):
            raise ReportUnreadableError(f"{kind.value} must be a JSON object", dataset_id)
        return data
