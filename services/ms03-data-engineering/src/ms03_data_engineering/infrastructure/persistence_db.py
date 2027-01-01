"""Connection and migration configuration for the independent MS03 catalogue."""

from alembic.config import Config
from sqlalchemy import URL, Engine, create_engine

from ms03_data_engineering.configuration.settings import Settings


def create_catalogue_engine(settings: Settings) -> Engine:
    """Connect as the MS03 role using a file-mounted password."""
    if settings.db_host is None:
        raise ValueError("PostgreSQL catalogue is not configured")
    url = URL.create("postgresql+psycopg", username="ms03", password=settings.db_password_file.read_text().strip(),
                     host=settings.db_host, database="ms03")
    return create_engine(url, pool_pre_ping=True, hide_parameters=True, connect_args={"connect_timeout": 3})


def migration_config() -> Config:
    """Locate migrations in the installed MS03 package."""
    config = Config()
    config.set_main_option("script_location", "ms03_data_engineering:migrations")
    return config
