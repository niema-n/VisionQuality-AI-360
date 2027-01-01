"""Alembic environment using the service's file-backed database settings."""

from alembic import context

from ms07_authentication.configuration.settings import Settings
from ms07_authentication.infrastructure.database import Database, metadata

if context.is_offline_mode():
    context.configure(dialect_name="postgresql", target_metadata=metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    database = Database(Settings().database_url())
    try:
        with database.engine.connect() as connection:
            context.configure(connection=connection, target_metadata=metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        database.engine.dispose()
