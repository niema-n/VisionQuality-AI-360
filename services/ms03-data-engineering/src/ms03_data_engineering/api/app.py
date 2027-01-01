"""FastAPI application factory. Run with ``uvicorn ms03_data_engineering.api.app:create_app --factory``."""

from __future__ import annotations

import logging
import os
import platform

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from vq360_observability import install_metrics, new_registry

from ms03_data_engineering import API_VERSION, SERVICE_NAME, __version__
from ms03_data_engineering.api.catalogue import router as catalogue_router
from ms03_data_engineering.api.publication import router as publication_router
from ms03_data_engineering.api.routes import router
from ms03_data_engineering.application.dataset_queries import DatasetQueryService
from ms03_data_engineering.configuration.settings import Settings, get_settings
from ms03_data_engineering.domain.errors import (
    DatasetNotFoundError,
    DomainError,
    ReportNotFoundError,
    ReportUnreadableError,
    UnsafePathError,
)
from ms03_data_engineering.infrastructure.catalog import load_catalog
from ms03_data_engineering.infrastructure.jwks import JwksCache
from ms03_data_engineering.infrastructure.persistence_db import create_catalogue_engine
from ms03_data_engineering.infrastructure.report_repository import FileReportRepository
from ms03_data_engineering.infrastructure.session_authority import SessionAuthority
from ms03_data_engineering.telemetry import DataTelemetry

logger = logging.getLogger(SERVICE_NAME)

STATUS_BY_ERROR: dict[type[DomainError], int] = {
    DatasetNotFoundError: 404,
    ReportNotFoundError: 404,
    UnsafePathError: 400,
    ReportUnreadableError: 500,
}


def _error(
    status: int, code: str, message: str, dataset_id: str | None = None, headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = {"error": {"code": code, "message": message, "dataset_id": dataset_id}}
    return JSONResponse(status_code=status, content=body, headers=headers)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    catalog = load_catalog(settings.config_dir, settings.catalog_file)  # fails fast on an invalid catalogue
    app = FastAPI(
        title="VisionQuality AI 360 - MS03 Data Engineering Service",
        version=__version__,
        description="Dataset audit and catalogue reads, with session-authorized publication on the HTTPS listener.",
    )
    app.state.settings = settings
    app.state.catalogue_engine = create_catalogue_engine(settings) if settings.db_host else None
    app.state.file_catalogue = catalog
    authority = SessionAuthority(settings) if settings.authority_origin is not None else None
    app.state.session_authority = authority
    if authority is None:
        app.state.auth_tokens = JwksCache(settings.jwt_issuer, settings.jwks_url)
    else:
        jwks = f"{settings.authority_origin.rstrip('/')}/.well-known/jwks.json"
        app.state.auth_tokens = JwksCache(settings.jwt_issuer, jwks, authority.context)
    app.state.service_info = {
        "service": SERVICE_NAME, "version": __version__, "api_version": API_VERSION,
        "python_version": platform.python_version(),
    }
    app.state.queries = DatasetQueryService(catalog, FileReportRepository(settings.reports_root, settings.max_report_bytes))
    registry = new_registry()
    telemetry = DataTelemetry(registry, app.state.catalogue_engine, len(catalog))

    @app.exception_handler(DomainError)
    async def domain_error_handler(_: Request, exc: DomainError) -> JSONResponse:
        status = STATUS_BY_ERROR.get(type(exc), 500)
        telemetry.errors.inc(code="domain_error")
        if status >= 500:
            logger.error("%s: %s (dataset=%s)", exc.code, exc.message, exc.dataset_id)
        return _error(status, exc.code, exc.message, exc.dataset_id)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        telemetry.errors.inc(code="invalid_request")
        fields = ",".join(".".join(str(p) for p in e["loc"]) for e in exc.errors())
        return _error(422, "invalid_request", f"invalid parameter(s): {fields}")

    @app.exception_handler(StarletteHTTPException)
    async def http_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {
            401: "unauthenticated", 403: "forbidden", 404: "not_found", 405: "method_not_allowed",
            409: "conflict", 422: "invalid_publication", 503: "unavailable",
        }
        telemetry.errors.inc(code=code.get(exc.status_code, "http_error"))
        return _error(exc.status_code, code.get(exc.status_code, "http_error"), str(exc.detail), headers=exc.headers)

    app.include_router(router)
    app.include_router(catalogue_router)
    app.include_router(publication_router)
    install_metrics(app, version=__version__, registry=registry)  # last: the outermost middleware
    logger.info("MS03 started: %d catalogued dataset(s), pid=%d", len(catalog), os.getpid())
    return app
