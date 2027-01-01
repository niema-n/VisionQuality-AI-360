"""Versioned validation of the audited dataset manifests."""

import math
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath

import pandas as pd
import pandera.pandas as pa
from pandera.errors import SchemaErrors

from ms03_data_engineering.dataset_audit import (
    DEMO_AMBIGUOUS,
    DEMO_NOT_USED,
    DEMO_UNKNOWN,
    DEMO_USED,
    AuditConfig,
    ImageInfo,
    check_mask,
    inspect_image,
    make_image_id,
)
from ms03_data_engineering.domain.errors import UnsafePathError
from ms03_data_engineering.infrastructure.paths import check_relative, resolve_confined

SCHEMA_VERSION = "1.0"
SHA256 = r"^[0-9a-f]{64}$"


@dataclass(frozen=True)
class QualityIssue:
    severity: str
    code: str
    field: str
    row: str | None = None


class PipelineRejected(ValueError):
    """A manifest with blocking findings cannot be published."""

    def __init__(self, issues: list[QualityIssue]):
        self.issues = issues
        super().__init__("Pipeline quality checks failed")

    def report(self) -> dict:
        return {"decision": "FAIL", "quarantine": "dataset_version", "issues": [asdict(issue) for issue in self.issues]}


def safe_path(value: str) -> bool:
    """Accept only canonical nonempty relative POSIX file paths."""
    try:
        return value != "." and check_relative(value).as_posix() == value
    except UnsafePathError:
        return False


PATH = pa.Check(lambda values: values.map(safe_path), name="relative_path")
HASH = pa.Check.str_matches(SHA256)
FILE_SCHEMA = pa.DataFrameSchema({
    "relative_path": pa.Column(str, PATH, unique=True),
    "file_kind": pa.Column(str, pa.Check.isin(["image", "mask", "license", "readme", "other"])),
    "sha256": pa.Column(str, HASH),
    "file_size_bytes": pa.Column("int64", pa.Check.ge(0)),
}, strict=True)


def image_schema(config: AuditConfig) -> pa.DataFrameSchema:
    """Build the schema using the catalogue dataset's allowed split and labels."""
    return pa.DataFrameSchema({
        "image_id": pa.Column(str, pa.Check.str_length(min_value=1), unique=True),
        "dataset_name": pa.Column(str, pa.Check.eq(config.dataset_name)),
        "product_category": pa.Column(str, pa.Check.eq(config.product_category)),
        "original_split": pa.Column(str, pa.Check.isin(config.allowed_splits)),
        "relative_image_path": pa.Column(str, PATH, unique=True),
        "label": pa.Column(str, pa.Check.isin(["normal", "anomalous"])),
        "defect_type": pa.Column(str, pa.Check.isin(config.allowed_defect_types) if config.allowed_defect_types else None),
        "relative_mask_path": pa.Column(str, pa.Check(lambda s: s.map(lambda p: p == "" or safe_path(p)))),
        "image_sha256": pa.Column(str, HASH),
        "mask_sha256": pa.Column(str, pa.Check.str_matches(r"^(?:[0-9a-f]{64})?$")),
        "width": pa.Column("int32", pa.Check.gt(0)),
        "height": pa.Column("int32", pa.Check.gt(0)),
        "channels": pa.Column("int8", pa.Check.isin([1, 2, 3, 4])),
        "file_size_bytes": pa.Column("int64", pa.Check.gt(0)),
        "image_valid": pa.Column(bool, pa.Check.eq(True)),
        "mask_valid": pa.Column("boolean", nullable=True),
        "defect_area_ratio": pa.Column("float64", pa.Check.in_range(0, 1)),
        "previously_seen_demo": pa.Column(bool),
        "used_in_demo_training": pa.Column(bool),
        "demo_training_status": pa.Column(str, pa.Check.isin([DEMO_USED, DEMO_NOT_USED, DEMO_UNKNOWN, DEMO_AMBIGUOUS])),
        "image_format": pa.Column(str),
        "pixel_mode": pa.Column(str),
        "pixel_dtype": pa.Column(str),
        "pixel_sha256": pa.Column(str, HASH),
        "issues": pa.Column(str),
    }, strict=True)


def validate_manifests(
    images: pd.DataFrame, files: pd.DataFrame, config: AuditConfig, source: Path,
) -> list[QualityIssue]:
    """Collect schema and relational findings, retaining the offending row reference."""
    errors = []
    for frame, schema in ((images, image_schema(config)), (files, FILE_SCHEMA)):
        try:
            schema.validate(frame, lazy=True)
        except SchemaErrors as exc:
            for failure in exc.failure_cases.itertuples(index=False):
                row = None if pd.isna(failure.index) else str(failure.index)
                field = failure.failure_case if failure.check == "column_in_dataframe" else failure.column
                errors.append(QualityIssue("error", str(failure.check), str(field), row))
    if errors:
        return errors

    lookup = files.set_index("relative_path")
    seen_demo = {PurePosixPath(path).as_posix() for path in config.previously_seen_demo}
    mask_paths = images.loc[images["relative_mask_path"].ne(""), "relative_mask_path"]
    for kind, paths in (("image", images["relative_image_path"]), ("mask", mask_paths)):
        if set(paths) != set(files.loc[files["file_kind"].eq(kind), "relative_path"]) or paths.duplicated().any():
            errors.append(QualityIssue("error", "file_coverage", kind))
    for row in images.itertuples():
        path = Path(row.relative_image_path)
        defect, split = row.defect_type, row.original_split
        row_id = str(row.Index)
        anomalous = row.label == "anomalous"
        if (path.parts[:-1] != (split, defect) or anomalous != (defect != "good")
                or row.image_id != make_image_id(config.dataset_name, config.product_category, split, defect, path.stem)
                or (split == "train" and config.allowed_train_defect_types is not None
                    and defect not in config.allowed_train_defect_types)):
            errors.append(QualityIssue("error", "image_identity", "image_id", row_id))
        if row.relative_image_path in lookup.index:
            entry = lookup.loc[row.relative_image_path]
            if (entry.file_kind, entry.sha256, entry.file_size_bytes) != ("image", row.image_sha256, row.file_size_bytes):
                errors.append(QualityIssue("error", "image_inventory_mismatch", "image_sha256", row_id))
        if (row.used_in_demo_training != (row.demo_training_status == DEMO_USED)
                or row.previously_seen_demo != (row.relative_image_path in seen_demo)):
            errors.append(QualityIssue("error", "demo_traceability", "demo_training_status", row_id))
        if not anomalous:
            if row.relative_mask_path or row.mask_sha256 or not pd.isna(row.mask_valid) or row.defect_area_ratio != 0:
                errors.append(QualityIssue("error", "unexpected_mask", "relative_mask_path", row_id))
            continue
        expected = f"ground_truth/{defect}/{path.stem}{config.mask_suffix}.png"
        if (row.relative_mask_path != expected or expected not in lookup.index
                or lookup.loc[expected, "file_kind"] != "mask" or lookup.loc[expected, "sha256"] != row.mask_sha256
                or pd.isna(row.mask_valid) or not row.mask_valid):
            errors.append(QualityIssue("error", "mask_reference", "relative_mask_path", row_id))
            continue
        mask = inspect_image(resolve_confined(source, expected), keep_array=True)
        valid, ratio, _ = check_mask(mask, ImageInfo(decoded=True, width=row.width, height=row.height))
        if not valid or ratio is None or not math.isclose(ratio, row.defect_area_ratio, abs_tol=5.1e-9):
            errors.append(QualityIssue("error", "mask_geometry_or_area", "defect_area_ratio", row_id))
    return errors
