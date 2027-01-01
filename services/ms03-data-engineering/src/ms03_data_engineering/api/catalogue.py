"""Read-only endpoints for the PostgreSQL publication catalogue."""

from collections.abc import Iterator
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import BaseModel
from sqlalchemy import Connection, func, select
from sqlalchemy.exc import SQLAlchemyError

from ms03_data_engineering.api.security import require_permission
from ms03_data_engineering.domain.models import DATASET_ID_PATTERN
from ms03_data_engineering.infrastructure.persistence_schema import datasets, events, operations, publications, references, versions
from ms03_data_engineering.schemas.api import ErrorResponse


class CatalogueDataset(BaseModel):
    id: str
    name: str
    category: str
    license: str


class CatalogueVersion(BaseModel):
    version: str
    parent_version: str | None


class CataloguePublication(BaseModel):
    layer: str
    ready_at: datetime
    reference_count: int
    quality: dict


class OperationEvent(BaseModel):
    event: str
    at: datetime


class CatalogueOperation(BaseModel):
    id: UUID
    dataset_id: str
    version: str
    state: str
    attempts: int
    updated_at: datetime
    events: list[OperationEvent]


DatasetId = Annotated[str, Path(pattern=DATASET_ID_PATTERN, max_length=64)]
Version = Annotated[str, Path(pattern=r"^[0-9a-f]{64}$")]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=1000000)]
router = APIRouter(
    prefix="/api/v1", tags=["catalogue"], dependencies=[Depends(require_permission("datasets:read"))],
    responses={
        401: {"model": ErrorResponse, "headers": {"WWW-Authenticate": {"schema": {"type": "string"}}}},
        403: {"model": ErrorResponse}, 503: {"model": ErrorResponse},
    },
)


def _connection(request: Request) -> Iterator[Connection]:
    engine = request.app.state.catalogue_engine
    if engine is None:
        raise HTTPException(503, "PostgreSQL catalogue is unavailable")
    try:
        with engine.connect() as connection:
            yield connection
    except SQLAlchemyError:
        raise HTTPException(503, "PostgreSQL catalogue is unavailable") from None


DB = Annotated[Connection, Depends(_connection)]
NOT_FOUND = {404: {"model": ErrorResponse}}


@router.get("/catalogue", response_model=list[CatalogueDataset])
def list_catalogue(db: DB, limit: Limit = 50, offset: Offset = 0):
    """List persisted catalogue entries."""
    return db.execute(select(datasets).order_by(datasets.c.id).limit(limit).offset(offset)).mappings().all()


@router.get("/catalogue/{dataset_id}/versions", response_model=list[CatalogueVersion], responses=NOT_FOUND)
def list_versions(dataset_id: DatasetId, db: DB, limit: Limit = 50, offset: Offset = 0):
    """List versions that have a ready publication."""
    if db.scalar(select(datasets.c.id).where(datasets.c.id == dataset_id)) is None:
        raise HTTPException(404, "Catalogue dataset not found")
    published = select(publications.c.version).where(publications.c.dataset_id == dataset_id, publications.c.ready_at.is_not(None))
    return db.execute(select(versions.c.version, versions.c.parent_version).where(
        versions.c.dataset_id == dataset_id, versions.c.version.in_(published),
    ).order_by(versions.c.version).limit(limit).offset(offset)).mappings().all()


@router.get("/catalogue/{dataset_id}/versions/{version}/publications",
            response_model=list[CataloguePublication], responses=NOT_FOUND)
def list_publications(dataset_id: DatasetId, version: Version, db: DB):
    """Return ready publications and their quality summaries."""
    count = select(func.count()).select_from(references).where(
        references.c.dataset_id == publications.c.dataset_id, references.c.version == publications.c.version,
        references.c.layer == publications.c.layer,
    ).scalar_subquery()
    query = select(publications.c.layer, publications.c.quality, publications.c.ready_at, count.label("reference_count")).where(
        publications.c.dataset_id == dataset_id, publications.c.version == version, publications.c.ready_at.is_not(None),
    ).order_by(publications.c.layer)
    rows = db.execute(query).mappings().all()
    if not rows:
        raise HTTPException(404, "Ready publication not found")
    return rows


@router.get("/operations/{operation_id}", response_model=CatalogueOperation, responses=NOT_FOUND)
def get_operation(operation_id: UUID, db: DB):
    """Return operation state and the most recent transition events."""
    operation = db.execute(select(operations).where(operations.c.id == str(operation_id))).mappings().one_or_none()
    if operation is None:
        raise HTTPException(404, "Operation not found")
    history = db.execute(select(events.c.event, events.c.at).where(
        events.c.operation_id == str(operation_id),
    ).order_by(events.c.id.desc()).limit(50)).mappings().all()
    return {**operation, "events": list(reversed(history))}
