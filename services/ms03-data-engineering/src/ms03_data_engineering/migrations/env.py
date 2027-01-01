"""Alembic runtime for the dedicated MS03 database."""

from alembic import context

from ms03_data_engineering.configuration.settings import Settings
from ms03_data_engineering.infrastructure.persistence_db import create_catalogue_engine
from ms03_data_engineering.infrastructure.persistence_schema import metadata

engine = create_catalogue_engine(Settings())
try:
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=metadata)
        with context.begin_transaction():
            context.run_migrations()
finally:
    engine.dispose()
