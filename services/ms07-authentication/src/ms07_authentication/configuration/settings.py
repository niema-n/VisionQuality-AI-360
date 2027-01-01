"""Runtime configuration and file-backed database credentials."""

from pathlib import Path

from pydantic import AnyHttpUrl, Field, TypeAdapter, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class Settings(BaseSettings):
    """MS07 environment variables and safe defaults."""

    model_config = SettingsConfigDict(env_prefix="MS07_", hide_input_in_errors=True)

    db_host: str = "127.0.0.1"
    db_port: int = Field(default=5432, ge=1, le=65535)
    db_name: str = "ms07"
    db_user: str = "ms07"
    db_password_file: Path = Path(".secrets/db-password")
    db_sslmode: str = "prefer"
    signing_key_file: Path = Path(".secrets/signing-key.pem")
    previous_public_keys_dir: Path | None = None
    issuer: str = "http://127.0.0.1:8107"
    access_ttl_seconds: int = Field(default=300, ge=15, le=300)
    refresh_ttl_seconds: int = Field(default=604800, ge=300, le=2592000)
    login_window_seconds: int = Field(default=300, ge=10, le=3600)
    login_account_limit: int = Field(default=5, ge=1, le=50)
    login_peer_limit: int = Field(default=50, ge=1, le=500)
    authority_listener: bool = False

    @field_validator("issuer")
    @classmethod
    def validate_issuer(cls, issuer: str) -> str:
        """Require a stable HTTPS issuer, allowing HTTP for loopback development."""
        url = TypeAdapter(AnyHttpUrl).validate_python(issuer)
        if url.query or url.fragment or url.username or url.password:
            raise ValueError("Issuer cannot contain credentials, a query, or a fragment")
        if url.scheme == "http" and url.host not in {"localhost", "127.0.0.1", "[::1]"}:
            raise ValueError("Issuer requires HTTPS outside loopback")
        return issuer

    def database_url(self) -> URL:
        """Read the database credential without including it in diagnostic output."""
        password = self.db_password_file.read_text(encoding="utf-8").strip()
        if len(password) < 32:
            raise ValueError("Database credential file must contain at least 32 characters")
        return URL.create(
            "postgresql+psycopg", username=self.db_user, password=password, host=self.db_host,
            port=self.db_port, database=self.db_name, query={"sslmode": self.db_sslmode},
        )
