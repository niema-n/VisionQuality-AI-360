"""Domain objects of MS03."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

DATASET_ID_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,63}$"
_DATASET_ID_RE = re.compile(DATASET_ID_PATTERN)
SUPPORTED_REPORT_SCHEMAS = ("1.0", "1.1")


def is_valid_dataset_id(value: str) -> bool:
    return bool(_DATASET_ID_RE.fullmatch(value))


class ReportKind(StrEnum):
    """Reports produced by the audit engine (T2.1), stored as ``<reports_root>/<dataset_id>/<file>``."""

    PROFILE = "dataset_profile.json"
    QUALITY = "dataset_quality_report.json"


@dataclass(frozen=True)
class DatasetArchive:
    """Provenance of the category archive used to prepare the source tree."""

    url: str
    sha256: str
    size_bytes: int


@dataclass(frozen=True)
class DatasetEntry:
    """A dataset authorised by the catalogue. All paths are relative to their configured root."""

    dataset_id: str
    dataset_name: str
    product_category: str
    dataset_dir: str
    audit_config: str
    description: str = ""
    license: str = ""
    demo_training_dir: str | None = None
    source_archive: DatasetArchive | None = None
