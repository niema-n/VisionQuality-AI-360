# ruff: noqa: E501
"""Versioned quality intelligence API protected by MS07 audience-bound JWTs."""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field
from vq360_jwt_contract import (
    INTROSPECTION_CLIENTS,
    QUALITY_MANAGE,
    QUALITY_READ,
    Audience,
    InvalidAccessToken,
    PrincipalType,
)
from vq360_jwt_contract.authority import AuthorityError, SessionAuthority
from vq360_jwt_contract.jwks import TokenVerifier
from vq360_observability import install_metrics, new_registry

from . import forecast, kpi, predictive
from .settings import Settings
from .store import Conflict, Store
from .telemetry import QualityTelemetry

Product = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")]
Source = Literal["operational", "qualification"]
STATUS = {"alert_not_found": 404, "insufficient_baseline_records": 422}


class ApiError(Exception):
    def __init__(self, code: str, status: int):
        super().__init__(code)
        self.code, self.status = code, status


class KpiEntry(BaseModel):
    product: Product
    source: Source
    kpis: dict


class Report(BaseModel):
    id: UUID
    run_id: UUID
    kind: str
    product: Product
    source: Source
    created_at: str
    status: str
    payload: dict


class Alert(BaseModel):
    id: UUID
    kind: str
    severity: Literal["info", "warning", "critical"]
    product: str
    source: str
    status: Literal["open", "acknowledged", "resolved"]
    title: str
    detail: dict
    first_seen: str
    last_seen: str
    occurrences: int
    acknowledged_by: UUID | None
    acknowledged_at: str | None
    note: str | None
    resolved_at: str | None
    automatic_action: Literal["none"]


class Acknowledgement(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    note: str = Field(min_length=3, max_length=300)


class BaselineRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    product: Product
    source: Source = "operational"
    limit: int = Field(default=200, ge=10, le=2000)
    created_after: str = Field(default="", pattern=r"^[0-9T:.+-]{0,40}$")
    note: str | None = Field(default=None, max_length=300)


class Baseline(BaseModel):
    id: UUID
    product: Product
    source: Source
    created_at: str
    created_by: UUID
    note: str | None
    size: int
    first_created_at: str
    last_created_at: str


class Run(BaseModel):
    id: UUID
    trigger: Literal["manual", "scheduled"]
    status: Literal["queued", "running", "succeeded", "failed"]
    requested_by: UUID | None
    created_at: str
    started_at: str | None
    finished_at: str | None
    prefect_flow_run_id: str | None
    summary: dict | None
    error: str | None


class SourceStatus(BaseModel):
    last_success_at: str | None
    last_error: str | None
    last_error_at: str | None
    records: list[dict]


class VideoOriginSummary(BaseModel):
    events: int
    sessions: int
    by_type: dict
    last_success_at: str | None
    last_error: str | None
    cursor: dict | None


class VideoSummary(BaseModel):
    simulation: VideoOriginSummary
    physical_unverified: VideoOriginSummary
    note: str


def create_app(settings: Settings | None = None, *, tokens=None, store=None, authority=None):
    config = settings or Settings()
    tokens = tokens or TokenVerifier(config.issuer, config.jwks, Audience.QUALITY)
    bearer = HTTPBearer(auto_error=False, bearerFormat="JWT")
    app = FastAPI(title="VisionQuality AI 360 MS05 Quality Intelligence", version="0.1.0", redoc_url=None)
    app.state.store = store or Store(config.database)
    authority_client = INTROSPECTION_CLIENTS[Audience.MS05_INTROSPECTION]
    app.state.authority = authority or SessionAuthority(
        config.authority, config.secret_directory / "ca.pem",
        config.secret_directory / authority_client, authority_client, "quality-introspection",
    )

    @app.middleware("http")
    async def private_response(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(ApiError)
    @app.exception_handler(AuthorityError)
    async def api_error(_request, exc):
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
        return JSONResponse({"code": exc.code}, status_code=exc.status, headers=headers)

    @app.exception_handler(Conflict)
    async def conflict(_request, exc):
        return JSONResponse({"code": exc.code}, status_code=STATUS.get(exc.code, 409))

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, _exc):
        return JSONResponse({"code": "invalid_request"}, status_code=422)

    def require(permission):
        def check(credential: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
            if credential is None:
                raise ApiError("invalid_access_token", 401)
            try:
                principal = tokens.verify(credential.credentials)
            except InvalidAccessToken:
                raise ApiError("invalid_access_token", 401) from None
            if permission not in principal.permissions or principal.kind != PrincipalType.USER:
                raise ApiError("insufficient_permissions", 403)
            return principal, credential.credentials
        return check

    read, manage = Depends(require(QUALITY_READ)), Depends(require(QUALITY_MANAGE))

    def live_permission(request, token):
        return lambda: request.app.state.authority.require(token, QUALITY_MANAGE)

    @app.get("/health/live")
    def live():
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready(request: Request):
        request.app.state.store.sync_state()
        return {"status": "ok"}

    @app.get("/v1/kpis", response_model=list[KpiEntry])
    def kpis(request: Request, product: Product | None = None, source: Source | None = None,
             window_hours: Annotated[int, Query(ge=1, le=2160)] = config.kpi_window_hours, _actor=read):
        state = request.app.state.store
        stamp = datetime.now(UTC)
        since = (stamp - timedelta(hours=window_hours)).isoformat()
        entries = []
        for item_product, item_source in state.scopes():
            if product not in {None, item_product} or source not in {None, item_source}:
                continue
            rows = state.records(item_product, item_source, since=since)
            if rows:
                entries.append({"product": item_product, "source": item_source,
                                "kpis": kpi.compute(rows, item_product, stamp.isoformat(), window_hours)})
        return entries

    def reports(kind):
        def listing(request: Request, product: Product | None = None, source: Source | None = None,
                    limit: Annotated[int, Query(ge=1, le=100)] = 20, _actor=read):
            return request.app.state.store.reports(kind, product, source, limit)
        return listing

    for path, kind in (("/v1/kpis/history", "kpi"), ("/v1/drift-reports", "drift"),
                       ("/v1/performance-reports", "performance"),
                       ("/v1/predictive-reports", "predictive")):
        app.get(path, response_model=list[Report])(reports(kind))

    @app.get("/v1/alerts", response_model=list[Alert])
    def alerts(request: Request, status: Literal["open", "acknowledged", "resolved"] | None = None,
               product: Product | None = None,
               limit: Annotated[int, Query(ge=1, le=200)] = 50, _actor=read):
        return request.app.state.store.alerts(status, product, limit)

    @app.post("/v1/alerts/{alert_id}/acknowledgements", response_model=Alert)
    def acknowledge(request: Request, alert_id: UUID, body: Acknowledgement, actor=manage):
        principal, token = actor
        return request.app.state.store.acknowledge(
            str(alert_id), str(principal.subject), body.note, authorize=live_permission(request, token),
        )

    @app.get("/v1/baselines", response_model=list[Baseline])
    def baselines(request: Request, product: Product | None = None, source: Source | None = None, _actor=read):
        return request.app.state.store.baselines(product, source)

    @app.post("/v1/baselines", response_model=Baseline, status_code=201)
    def create_baseline(request: Request, body: BaselineRequest, actor=manage):
        principal, token = actor
        return request.app.state.store.create_baseline(
            body.product, body.source, body.limit, body.created_after, config.drift_minimum, str(principal.subject),
            body.note, authorize=live_permission(request, token),
        )

    @app.post("/v1/runs", response_model=Run, status_code=202)
    def request_run(request: Request, actor=manage):
        principal, token = actor
        return request.app.state.store.enqueue_run(
            "manual", str(principal.subject), authorize=live_permission(request, token),
        )

    @app.get("/v1/runs", response_model=list[Run])
    def runs(request: Request, limit: Annotated[int, Query(ge=1, le=100)] = 20, _actor=read):
        return request.app.state.store.runs(limit)

    @app.get("/v1/runs/{run_id}", response_model=Run)
    def run(request: Request, run_id: UUID, _actor=read):
        item = request.app.state.store.run(str(run_id))
        if item is None:
            raise ApiError("run_not_found", 404)
        return item

    @app.get("/v1/sources/status", response_model=SourceStatus)
    def source_status(request: Request, _actor=read):
        return request.app.state.store.sync_state()

    @app.get("/v1/video-events/summary", response_model=VideoSummary)
    def video_events_summary(request: Request, _actor=read):
        """Video events ingested from MS01, per origin. Simulation and unverified physical inspections are NEVER added together and feed no KPI."""
        return {**request.app.state.store.video_summary(),
                "note": "Experimental tracking events; simulation and physical_unverified are kept apart; no conformity is derived from them."}

    @app.get("/v1/forecasts")
    def quality_forecast(request: Request, product: Product, source: Source = "operational",
                         simulate: bool = False, _actor=read):
        rows = [] if simulate else request.app.state.store.records(product, source, newest=4000)
        return forecast.evaluate(rows, source, simulate=simulate)

    @app.get("/v1/predictive/experiment")
    def predictive_experiment(_actor=read):
        """Pre-registered SYNTHETIC evaluation (L15ter): comparison, calibration, SHAP, MLflow runs, reasons for non-promotion."""
        try:
            return predictive.load_bundle()
        except predictive.BundleError as exc:
            raise ApiError(str(exc), 503) from None

    @app.get("/v1/predictive/reference")
    def predictive_reference(request: Request, product: Product, source: Source = "operational", _actor=read):
        """Unqualified reference rule B2 on real MS01 facts, or an explicit abstention. Never raises an alert."""
        try:
            predictive.load_bundle()
        except predictive.BundleError as exc:
            raise ApiError(str(exc), 503) from None
        rows = request.app.state.store.records(product, source, newest=4000)
        rows.reverse()
        return predictive.reference(rows, product, source, minimum_inspections=config.predictive_min_inspections,
                                    minimum_history_days=config.predictive_min_history_days)

    registry = new_registry()
    QualityTelemetry(registry, app.state.store, config)
    install_metrics(app, version=app.version, registry=registry)  # last: the outermost middleware
    return app
