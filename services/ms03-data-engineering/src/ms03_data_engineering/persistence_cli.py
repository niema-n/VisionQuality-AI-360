"""Local operator entry point for the dedicated MS03 publication catalogue."""

import argparse
import json
import sys
from pathlib import Path
from time import perf_counter
from uuid import UUID

from alembic import command
from alembic.util import CommandError
from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy.exc import SQLAlchemyError

from ms03_data_engineering.application.persist_publication import persist, restore
from ms03_data_engineering.application.publication_plan import build_plan
from ms03_data_engineering.configuration.settings import Settings
from ms03_data_engineering.domain.errors import DomainError
from ms03_data_engineering.infrastructure.catalog import load_catalog
from ms03_data_engineering.infrastructure.object_store import ObjectStore
from ms03_data_engineering.infrastructure.persistence_db import create_catalogue_engine, migration_config


def main(argv: list[str] | None = None) -> int:
    """Run an explicitly requested migration, publication or restore."""
    parser = argparse.ArgumentParser(prog="ms03-persistence", description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("migrate")
    actions.add_parser("check")
    publish = actions.add_parser("publish")
    publish.add_argument("dataset_id")
    publish.add_argument("gold_version")
    recovery = actions.add_parser("restore")
    recovery.add_argument("operation_id", type=UUID)
    recovery.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    started = perf_counter()
    try:
        if args.action == "migrate":
            command.upgrade(migration_config(), "head")
            result = {"migration": "head"}
        elif args.action == "check":
            command.check(migration_config())
            result = {"migration": "matches catalogue schema"}
        else:
            settings = Settings()
            engine = create_catalogue_engine(settings)
            try:
                store = ObjectStore(settings)
                if args.action == "publish":
                    catalogue = load_catalog(settings.config_dir, settings.catalog_file)
                    result = persist(engine, store, build_plan(settings, catalogue, args.dataset_id, args.gold_version))
                else:
                    output = args.output.resolve()
                    if any(output.is_relative_to(root.resolve()) for root in
                           (settings.datasets_root, settings.reports_root, settings.silver_root, settings.gold_root)):
                        raise ValueError("Restore output must be separate from the publication inputs")
                    result = restore(engine, store, str(args.operation_id), output)
            finally:
                engine.dispose()
    except (SQLAlchemyError, BotoCoreError, ClientError, CommandError) as exc:
        print(json.dumps({"error": type(exc).__name__, "action": args.action}), file=sys.stderr)
        return 1
    except (ValueError, OSError, DomainError, KeyError, TypeError) as exc:
        print(json.dumps({"error": type(exc).__name__, "action": args.action}), file=sys.stderr)
        return 2
    print(json.dumps({**result, "elapsed_seconds": round(perf_counter() - started, 3)}))
    return 0
