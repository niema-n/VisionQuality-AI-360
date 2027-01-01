"""Operator-provided configuration for the standalone inference service."""

from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MS02_")

    issuer: str = "http://127.0.0.1:8107"
    jwks_url: str = "http://ms07-auth:8000/.well-known/jwks.json"
    model_dir: Path = Path("/models")
    cache_entries: int = Field(default=2, ge=1, le=3)
    cpu_threads: int = Field(default=4, ge=1, le=4)
    concurrent_analyses: int = Field(default=2, ge=1, le=4)  # MS02_CONCURRENT_ANALYSES, shared by every stream
    live_streams: int = Field(default=3, ge=1, le=6)  # MS02_LIVE_STREAMS, shared by live and tracking
    max_bytes: int = Field(default=8 * 2**20, ge=1, le=16 * 2**20)
    max_dimension: int = Field(default=4096, ge=1, le=4096)
    max_pixels: int = Field(default=4 * 2**20, ge=1, le=4 * 2**20)
    registry_origin: str | None = None
    detector_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")  # fail closed if best.bin differs
    spool_dir: Path | None = None  # durable spool of closed video-session records (unset: memory only)
    detector_dir: Path | None = None  # exploratory YOLO detector (OpenVINO); unset = /v1/detections is not exposed
    registry_token_origin: str | None = None
    registry_secret_file: Path = Path("/run/secrets/ms02-registry")
    live_origins: tuple[str, ...] = ("https://127.0.0.1:8443", "https://localhost:8443")

    @field_validator("issuer", "jwks_url")
    @classmethod
    def trusted_origin(cls, value: str):
        url = urlsplit(value)
        if (url.scheme not in {"http", "https"} or not url.hostname or url.username is not None
                or url.query or url.fragment or url.port == 0):
            raise ValueError("Expected a configured HTTP(S) URL")
        return value
