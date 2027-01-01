"""Environment-driven MS05 configuration."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MS05_")

    database: Path = Path("/quality/quality.db")
    issuer: str = "http://127.0.0.1:8107"
    jwks: str = "http://ms07-auth:8000/.well-known/jwks.json"
    auth: str = "http://ms07-auth:8000"
    authority: str = "https://ms07-authority:8443"
    inspections: str = "http://ms01-inspection:8000"
    secret_directory: Path = Path("/run/quality")
    kpi_window_hours: int = 168
    drift_window: int = 200
    drift_minimum: int = 30
    drift_share: float = 0.5
    drift_p_value: float = 0.05
    performance_window: int = 50
    performance_minimum: int = 20
    accuracy_floor: float = 0.80
    backlog_limit: int = 50
    backlog_hours: int = 72
    schedule_seconds: int = 600
    predictive_min_inspections: int = 20
    predictive_min_history_days: int = 14
    predictive_monitor_minimum: int = 24
