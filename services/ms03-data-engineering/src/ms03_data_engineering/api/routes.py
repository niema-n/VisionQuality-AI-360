"""HTTP routes. Consultation only: reports are read from disk, the audit is never recomputed here."""

from __future__ import annotations

import os
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request
from fastapi.responses import JSONResponse

from ms03_data_engineering.api.security import require_permission
from ms03_data_engineering.application.dataset_queries import DatasetQueryService
from ms03_data_engineering.domain.models import DATASET_ID_PATTERN, SUPPORTED_REPORT_SCHEMAS
from ms03_data_engineering.schemas.api import (
    DatasetList,
    DatasetProfile,
    ErrorResponse,
    Liveness,
    QualityReport,
    Readiness,
    ServiceInfo,
)

router = APIRouter()
business = APIRouter(
    prefix="/api/v1",
    dependencies=[Depends(require_permission("datasets:read"))],
    responses={
        401: {"model": ErrorResponse, "headers": {"WWW-Authenticate": {"schema": {"type": "string"}}}},
        403: {"model": ErrorResponse},
    },
)
DatasetId = Annotated[str, Path(pattern=DATASET_ID_PATTERN, max_length=64, description="Catalogue identifier")]
ERRORS = {404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}, 500: {"model": ErrorResponse}}


def _queries(request: Request) -> DatasetQueryService:
    return request.app.state.queries


@router.get("/health/live", response_model=Liveness, tags=["health"])
def live() -> Liveness:
    return Liveness()


@router.get("/health/ready", response_model=Readiness, tags=["health"], responses={503: {"model": Readiness}})
def ready(request: Request):
    settings = request.app.state.settings

    def readable(path) -> bool:
        return path.is_dir() and os.access(path, os.R_OK | os.X_OK)

    checks = {
        "catalog_loaded": bool(_queries(request).catalog),
        "datasets_root_readable": readable(settings.datasets_root),
        "reports_root_readable": readable(settings.reports_root),
    }
    body = Readiness(status="ready" if all(checks.values()) else "not_ready", checks=checks)
    return body if body.status == "ready" else JSONResponse(status_code=503, content=body.model_dump())


@business.get("/info", response_model=ServiceInfo, tags=["service"])
def info(request: Request) -> ServiceInfo:
    return ServiceInfo(
        **request.app.state.service_info,
        supported_report_schemas=list(SUPPORTED_REPORT_SCHEMAS),
        catalog_datasets=len(_queries(request).catalog),
    )


@business.get("/datasets", response_model=DatasetList, tags=["datasets"])
def list_datasets(request: Request) -> DatasetList:
    return _queries(request).list_datasets()


@business.get("/datasets/{dataset_id}/profile", response_model=DatasetProfile, tags=["datasets"], responses=ERRORS)
def dataset_profile(dataset_id: DatasetId, request: Request) -> DatasetProfile:
    return _queries(request).get_profile(dataset_id)


@business.get("/datasets/{dataset_id}/quality", response_model=QualityReport, tags=["datasets"], responses=ERRORS)
def dataset_quality(dataset_id: DatasetId, request: Request) -> QualityReport:
    return _queries(request).get_quality(dataset_id)


router.include_router(business)
