"""Operator-controlled endpoints and model identity."""

from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from vq360_jwt_contract import Audience


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MS06_")

    database: Path = Path("/assistant/assistant.db")
    issuer: str = "http://127.0.0.1:8107"
    jwks: str = "http://ms07-auth:8000/.well-known/jwks.json"
    ollama: str = "http://host.docker.internal:11434"
    model: str = "qwen3-vl:2b-instruct"
    model_digest: str = Field(default="afc393e3572c07db0bc84aa460d928a16c75f3fbb9ca9e0dccc4fbd2dafb573e",
                              pattern=r"^[a-f0-9]{64}$")
    keep_alive: str = Field(default="30m", pattern=r"^(?:-1|\d{1,4}[smh])$")
    turn_seconds: int = Field(default=30, ge=5, le=120)
    cold_start_seconds: int = Field(default=150, ge=10, le=600)
    ms01: str = "http://ms01-inspection:8000"
    ms02: str = "http://ms02-vision:8000"
    ms03: str = "http://data:8000"
    ms04: str = "http://ms04-registry:8000"
    ms05: str = "http://ms05-quality:8000"

    @field_validator("ollama", "ms01", "ms02", "ms03", "ms04", "ms05")
    @classmethod
    def configured_origin(cls, value: str) -> str:
        parts = urlsplit(value)
        if (parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None
                or parts.path not in {"", "/"} or parts.query or parts.fragment):
            raise ValueError("Expected a configured HTTP(S) origin")
        return value.rstrip("/")

    def origins(self) -> dict[Audience, str]:
        return {Audience.INSPECTIONS: self.ms01, Audience.VISION: self.ms02, Audience.DATASETS: self.ms03,
                Audience.MODELS: self.ms04, Audience.QUALITY: self.ms05}
