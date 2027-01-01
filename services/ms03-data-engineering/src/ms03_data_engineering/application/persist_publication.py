"""Durable transfer plans, reconciliation and atomic catalogue publication."""

import os
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import Engine, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from ms03_data_engineering.application.publication_plan import PublicationPlan
from ms03_data_engineering.infrastructure.object_store import ObjectStore
from ms03_data_engineering.infrastructure.paths import resolve_confined
from ms03_data_engineering.infrastructure.persistence_schema import (
    categories,
    datasets,
    events,
    objects,
    operations,
    publications,
    references,
    versions,
)


class PublicationInProgress(ValueError):
    """Another publication is holding the dataset lock."""


def _register(connection, table, values: dict) -> None:
    """Insert immutable rows or compare every supplied attribute of an existing row."""
    connection.execute(insert(table).values(values).on_conflict_do_nothing())
    key = [column == values[column.name] for column in table.primary_key]
    existing = connection.execute(select(table).where(*key)).mappings().one()
    if any(existing[name] != value for name, value in values.items()):
        raise ValueError("Immutable catalogue metadata would change")


def _event(connection, operation: str, event: str) -> None:
    connection.execute(events.insert().values(operation_id=operation, event=event))


def _prepare(connection, plan: PublicationPlan) -> bool:
    entry = plan.entry
    dataset = entry.dataset_id
    _register(connection, categories, {"name": entry.product_category})
    _register(connection, datasets, {
        "id": dataset, "name": entry.dataset_name, "category": entry.product_category, "license": entry.license,
    })
    _register(connection, versions, {
        "dataset_id": dataset, "version": plan.silver_version, "parent_version": None, "provenance": plan.silver_provenance,
    })
    _register(connection, versions, {
        "dataset_id": dataset, "version": plan.gold_version, "parent_version": plan.silver_version,
        "provenance": plan.gold_provenance,
    })
    for layer, quality in plan.quality.items():
        _register(connection, publications, {
            "dataset_id": dataset, "version": plan.version_for(layer), "layer": layer, "quality": quality,
        })
    registered: set[str] = set()
    for artifact in plan.artifacts:
        if artifact.sha256 not in registered:
            _register(connection, objects, {"sha256": artifact.sha256, "size_bytes": artifact.size})
            registered.add(artifact.sha256)
        _register(connection, references, {
            "dataset_id": dataset, "version": plan.version_for(artifact.layer), "layer": artifact.layer,
            "relative_path": artifact.relative_path, "sha256": artifact.sha256, "kind": artifact.kind,
        })
    for layer in plan.quality:
        count = connection.scalar(select(func.count()).select_from(references).where(
            references.c.dataset_id == dataset, references.c.version == plan.version_for(layer), references.c.layer == layer,
        ))
        if count != sum(artifact.layer == layer for artifact in plan.artifacts):
            raise ValueError("Immutable publication reference set would change")

    previous = connection.scalar(select(operations.c.state).where(operations.c.id == plan.operation_id))
    if previous == "ready":
        return True
    if previous is None:
        connection.execute(operations.insert().values(
            id=plan.operation_id, dataset_id=dataset, version=plan.gold_version, state="transferring", attempts=1,
        ))
        _event(connection, plan.operation_id, "transfer_started")
    else:
        connection.execute(operations.update().where(operations.c.id == plan.operation_id).values(
            state="transferring", attempts=operations.c.attempts + 1, updated_at=func.now(),
        ))
        _event(connection, plan.operation_id, "transfer_resumed")
    return False


def _ready(connection, plan: PublicationPlan) -> None:
    for layer in plan.quality:
        connection.execute(publications.update().where(
            publications.c.dataset_id == plan.entry.dataset_id, publications.c.layer == layer,
            publications.c.version == plan.version_for(layer), publications.c.ready_at.is_(None),
        ).values(ready_at=func.now()))
    connection.execute(operations.update().where(operations.c.id == plan.operation_id).values(
        state="ready", updated_at=func.now(),
    ))
    _event(connection, plan.operation_id, "published")


def _mark_failed(connection, operation: str, event: str) -> None:
    try:
        with connection.begin():
            connection.execute(operations.update().where(operations.c.id == operation).values(
                state="failed", updated_at=func.now(),
            ))
            _event(connection, operation, event)
    except SQLAlchemyError:
        # The first committed plan stays recoverable if PostgreSQL went offline.
        pass


def persist(
    engine: Engine, store: ObjectStore, plan: PublicationPlan, *, authorize_commit: Callable[[], None] | None = None,
) -> dict:
    """Serialize catalogue changes, transfer and verify, then publish in one PostgreSQL transaction."""
    with engine.connect() as connection:
        key = func.hashtextextended(plan.entry.dataset_id, 72003)
        locked = connection.scalar(select(func.pg_try_advisory_lock(key)))
        connection.commit()
        if not locked:
            raise PublicationInProgress("Publication already running for this dataset")
        try:
            with connection.begin():
                existing = _prepare(connection, plan)
            uploaded = 0
            verified: set[str] = set()
            try:
                for artifact in plan.artifacts:
                    if artifact.sha256 not in verified:
                        uploaded += store.ensure(artifact.path, artifact.sha256, artifact.size)
                        verified.add(artifact.sha256)
            except Exception:
                if not existing:
                    _mark_failed(connection, plan.operation_id, "transfer_failed")
                raise
            if authorize_commit is not None:
                try:
                    authorize_commit()
                except Exception:
                    if not existing:
                        _mark_failed(connection, plan.operation_id, "authorization_interrupted")
                    raise
            if not existing:
                with connection.begin():
                    _ready(connection, plan)
            return {"operation_id": plan.operation_id, "state": "ready", "references": len(plan.artifacts),
                    "unique_objects": len(verified), "uploaded": uploaded, "reused_publication": existing}
        finally:
            try:
                connection.execute(select(func.pg_advisory_unlock(key)))
                connection.commit()
            except SQLAlchemyError:
                connection.invalidate()


def restore(engine: Engine, store: ObjectStore, operation_id: str, output: Path) -> dict:
    """Restore a ready release in a fresh, checksum-verified directory."""
    with engine.connect() as connection:
        operation = connection.execute(select(operations).where(
            operations.c.id == operation_id, operations.c.state == "ready",
        )).mappings().one_or_none()
        if operation is None:
            raise ValueError("Ready operation not found")
        silver = connection.scalar(select(versions.c.parent_version).where(
            versions.c.dataset_id == operation.dataset_id, versions.c.version == operation.version,
        ))
        refs = connection.execute(
            select(references, objects.c.size_bytes).join(objects).where(
                references.c.dataset_id == operation.dataset_id, references.c.version.in_([silver, operation.version]),
            ).order_by(references.c.layer, references.c.relative_path),
        ).all()
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() or output.is_symlink():
        raise ValueError("Restore destination already exists")
    with TemporaryDirectory(dir=output.parent, prefix=".restoring-") as work:
        staged = Path(work)
        for ref in refs:
            root = "gold" if ref.layer == "gold" else "bronze-silver"
            path = resolve_confined(staged, f"{root}/{ref.relative_path}")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as file:
                store.read(ref.sha256, ref.size_bytes, file)
        os.rename(staged, output)
    return {"operation_id": operation_id, "restored": len(refs)}
