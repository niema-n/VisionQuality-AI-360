"""Schema of ``config/catalog.json``."""

from __future__ import annotations

from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ms03_data_engineering.domain.models import DATASET_ID_PATTERN


class CatalogArchive(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size_bytes: int = Field(gt=0, strict=True)

    @field_validator("url")
    @classmethod
    def archive_url(cls, value: str) -> str:
        parsed = urlsplit(value)
        if (
            parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.password is not None
            or not parsed.path or parsed.query or parsed.fragment or any(char.isspace() for char in value)
        ):
            raise ValueError("Use a public HTTPS archive URL without credentials")
        return value


class CatalogEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: str = Field(pattern=DATASET_ID_PATTERN)
    dataset_name: str = Field(min_length=1, max_length=64)
    product_category: str = Field(min_length=1, max_length=64)
    dataset_dir: str = Field(description="Relative to MS03_DATASETS_ROOT.")
    audit_config: str = Field(description="Relative to MS03_CONFIG_DIR.")
    description: str = ""
    license: str = ""
    demo_training_dir: str | None = Field(None, description="Relative to MS03_EVIDENCE_ROOT.")
    source_archive: CatalogArchive | None = None


class CatalogFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"]
    datasets: list[CatalogEntry]
