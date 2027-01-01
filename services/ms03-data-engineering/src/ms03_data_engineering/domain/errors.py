"""Domain errors, translated to HTTP statuses by the API layer."""

from __future__ import annotations


class DomainError(Exception):
    code = "domain_error"

    def __init__(self, message: str, dataset_id: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.dataset_id = dataset_id


class CatalogError(DomainError):
    code = "catalog_invalid"


class DatasetNotFoundError(DomainError):
    code = "dataset_not_found"


class ReportNotFoundError(DomainError):
    code = "report_not_found"


class ReportUnreadableError(DomainError):
    code = "report_unreadable"


class UnsafePathError(DomainError):
    code = "unsafe_path"
