"""HTTP API contracts (v1). Report models mirror the audit engine outputs (report schema 1.0 and 1.1)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class _Report(BaseModel):
    # Unknown future fields are ignored rather than exposed: the contract is what is declared here.
    model_config = ConfigDict(extra="ignore")


# ------------------------------------------------------------------------------------------ errors / health
class ErrorBody(BaseModel):
    code: str
    message: str
    dataset_id: str | None = None


class ErrorResponse(BaseModel):
    error: ErrorBody


class Liveness(BaseModel):
    status: Literal["alive"] = "alive"


class Readiness(BaseModel):
    status: Literal["ready", "not_ready"]
    checks: dict[str, bool]


class ServiceInfo(BaseModel):
    service: str
    version: str
    api_version: str
    supported_report_schemas: list[str]
    python_version: str
    catalog_datasets: int


# ------------------------------------------------------------------------------------------ datasets
class ReportAvailability(BaseModel):
    profile: bool
    quality: bool


class DatasetSummary(BaseModel):
    dataset_id: str
    dataset_name: str
    product_category: str
    description: str
    license: str
    reports: ReportAvailability


class DatasetList(BaseModel):
    count: int
    datasets: list[DatasetSummary]


class NumericStats(_Report):
    count: int
    min: float | None
    max: float | None
    mean: float | None
    total: float


class LicenseFile(_Report):
    relative_path: str
    sha256: str


class DatasetProfile(_Report):
    schema_version: str
    dataset_name: str
    product_category: str
    dataset_root_name: str
    tree: dict[str, int]
    n_files_total: int
    n_images: int
    n_masks: int
    files_by_kind: dict[str, int]
    extensions: dict[str, int]
    total_size_bytes: int
    image_file_size_bytes: NumericStats
    mask_file_size_bytes: NumericStats
    image_dimensions: dict[str, int]
    image_width: NumericStats
    image_height: NumericStats
    image_channels: dict[str, int]
    image_pixel_modes: dict[str, int]
    image_pixel_dtypes: dict[str, int]
    image_formats: dict[str, int]
    mask_dimensions: dict[str, int]
    mask_pixel_modes: dict[str, int]
    mask_pixel_dtypes: dict[str, int]
    license_files: list[LicenseFile]
    license_present: bool
    readme_present: bool


class QualityCheck(_Report):
    name: str
    status: Literal["pass", "warn", "fail"]
    details: Any = None


class QualityIssue(_Report):
    relative_path: str
    severity: Literal["error", "warning"]
    code: str
    detail: str = ""


class QualitySummary(_Report):
    n_images: int
    n_images_valid: int
    n_normal: int
    n_anomalous: int
    n_masks: int
    n_masks_valid: int
    n_orphan_masks: int
    n_exact_duplicate_groups: int
    n_pixel_duplicate_groups: int
    n_train_test_duplicate_groups: int
    n_issues_error: int
    n_issues_warning: int
    # Schema 1.1 only.
    n_train_test_pixel_duplicate_groups: int | None = None
    n_rejected_entries: int | None = None
    demo_training_status: dict[str, int] | None = None


class SegmentationReadiness(_Report):
    ready: bool
    mask_value_sets: list[list[int]]
    defect_area_ratio: dict[str, float | None]
    defect_area_ratio_mean_by_type: dict[str, float]


class DuplicateGroup(_Report):
    sha256: str
    relative_image_paths: list[str]


class DemoTraceability(_Report):
    previously_seen_demo: list[str]
    demo_training: dict[str, Any] | None = None
    note: str = ""


class QualityReport(_Report):
    schema_version: str
    dataset_name: str
    product_category: str
    decision: Literal["PASS", "FAIL"]
    summary: QualitySummary
    checks: list[QualityCheck]
    segmentation_readiness: SegmentationReadiness
    duplicates: dict[str, list[DuplicateGroup]] = Field(default_factory=dict)
    demo_traceability: DemoTraceability
    issues: list[QualityIssue]
