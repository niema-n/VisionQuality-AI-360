"""HTTPS publication of a qualified release from the local catalogue."""

from collections.abc import Callable
from typing import Annotated, Literal
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from ms03_data_engineering.api.catalogue import DatasetId, Version
from ms03_data_engineering.api.security import publication_authorization
from ms03_data_engineering.application.persist_publication import PublicationInProgress, persist
from ms03_data_engineering.application.publication_plan import build_plan
from ms03_data_engineering.domain.errors import DomainError
from ms03_data_engineering.infrastructure.object_store import ObjectStore
from ms03_data_engineering.schemas.api import ErrorResponse

router = APIRouter(prefix="/api/v1", tags=["catalogue"])


class PublicationResult(BaseModel):
    operation_id: UUID
    state: Literal["ready"]
    references: int
    unique_objects: int
    uploaded: int
    reused_publication: bool


@router.post(
    "/catalogue/{dataset_id}/versions/{version}/publications", response_model=PublicationResult,
    responses={
        401: {"model": ErrorResponse, "headers": {"WWW-Authenticate": {"schema": {"type": "string"}}}},
        **dict.fromkeys((403, 404, 409, 422, 503), {"model": ErrorResponse}),
    },
)
def publish(
    dataset_id: DatasetId, version: Version, request: Request,
    authorize: Annotated[Callable[[], None], Depends(publication_authorization)],
):
    """Transfer and verify one qualified Gold release, then reauthorize before publication."""
    app = request.app.state
    if app.catalogue_engine is None:
        raise HTTPException(503, "Publication storage unavailable")
    if dataset_id not in app.file_catalogue:
        raise HTTPException(404, "Catalogue dataset not found")
    try:
        plan = build_plan(app.settings, app.file_catalogue, dataset_id, version)
    except FileNotFoundError:
        raise HTTPException(404, "Qualified release not found") from None
    except (ValueError, KeyError, TypeError, OSError, DomainError):
        raise HTTPException(422, "Publication inputs did not pass validation") from None
    try:
        store = ObjectStore(app.settings)
        try:
            return persist(app.catalogue_engine, store, plan, authorize_commit=authorize)
        finally:
            store.client.close()
    except PublicationInProgress:
        raise HTTPException(409, "Publication already running for this dataset") from None
    except (SQLAlchemyError, BotoCoreError, ClientError, OSError):
        raise HTTPException(503, "Publication storage unavailable") from None
    except ValueError:
        raise HTTPException(409, "Publication conflicts with immutable storage or catalogue metadata") from None
