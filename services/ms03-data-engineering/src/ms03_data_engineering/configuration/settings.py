"""Service settings, read from environment variables prefixed with ``MS03_`` (or a ``.env`` file)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MS03_", env_file=".env", env_file_encoding="utf-8", extra="ignore")

    config_dir: Path = Field(Path("config"), description="Directory of the catalogue and audit configurations.")
    catalog_file: str = Field("catalog.json", description="Catalogue file name, relative to config_dir.")
    datasets_root: Path = Field(Path("/data/datasets"), description="Read-only root of the authorised datasets.")
    reports_root: Path = Field(Path("/data/reports"), description="Root of the audit reports (<dataset_id>/...).")
    evidence_root: Path | None = Field(None, description="Optional root of demo-training evidence (read-only).")
    max_report_bytes: int = Field(20 * 1024 * 1024, gt=0, description="Upper bound on a report file size.")
    log_level: Literal["critical", "error", "warning", "info", "debug"] = "info"
    jwt_issuer: str = "http://127.0.0.1:8107"
    jwks_url: str = "http://127.0.0.1:8107/.well-known/jwks.json"
    db_host: str | None = None
    db_password_file: Path = Path("/run/secrets/db-password")
    s3_endpoint: str = "http://object-storage:9000"
    s3_user_file: Path = Path("/run/secrets/minio-app-user")
    s3_password_file: Path = Path("/run/secrets/minio-app-password")
    silver_root: Path = Path("/data/silver")
    gold_root: Path = Path("/data/gold")
    authority_origin: str | None = None
    authority_ca_file: Path = Path("/run/secrets/session-ca")
    authority_secret_file: Path = Path("/run/secrets/ms03-service-secret")

    @field_validator("authority_origin")
    @classmethod
    def validate_authority_origin(cls, value: str | None) -> str | None:
        """Require a fixed HTTPS origin for the session authority."""
        if value is not None:
            url = urlsplit(value)
            if (
                url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None
                or url.path not in {"", "/"} or url.query or url.fragment or any(char.isspace() for char in value)
            ):
                raise ValueError("Session authority must be a configured HTTPS origin")
            _ = url.port
        return value

    @field_validator("jwt_issuer", "jwks_url")
    @classmethod
    def validate_auth_url(cls, value: str) -> str:
        """Keep the configured URLs exact and confine plaintext to local MS07."""
        url = urlsplit(value)
        if (
            not url.hostname
            or url.username is not None
            or url.password is not None
            or url.query
            or url.fragment
            or any(char.isspace() for char in value)
            or url.scheme not in {"http", "https"}
            or (url.scheme == "http" and url.hostname not in {"127.0.0.1", "::1", "localhost", "ms07-auth"})
        ):
            raise ValueError("Use HTTPS or the local MS07 address for authentication configuration")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
