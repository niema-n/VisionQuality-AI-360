# ruff: noqa: E501
"""Versioned inspection API and human review workflow."""

import hashlib
import json
import re
import sqlite3
from asyncio import timeout
from contextlib import asynccontextmanager
from pathlib import Path
from threading import BoundedSemaphore
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, FastAPI, Header, Query, Request, Response
from fastapi import Path as PathParam
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from starlette.concurrency import run_in_threadpool
from vq360_jwt_contract import (
    INSPECTION_ANALYTICS,
    INSPECTION_CREATE,
    INSPECTION_EXPORT,
    INSPECTION_REVIEW,
    MS01_INTROSPECTION_CLIENT,
    Audience,
    InvalidAccessToken,
    PrincipalType,
)
from vq360_jwt_contract.authority import AuthorityError, SessionAuthority
from vq360_jwt_contract.jwks import TokenVerifier
from vq360_observability import install_metrics, new_registry

from .domain import Product, Review, Source, Verdict, WorkflowError
from .images import MAX_IMAGE_BYTES, inspect_image
from .store import Store
from .telemetry import InspectionTelemetry
from .upstream import WorkflowClients


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MS01_")

    database: Path = Path("/inspections/workflow.db")
    excluded_hashes: Path = Path("/run/excluded/sha256.txt")
    issuer: str = "http://127.0.0.1:8107"
    auth: str = "http://ms07-auth:8000"
    jwks: str = "http://ms07-auth:8000/.well-known/jwks.json"
    authority: str = "https://ms07-authority:8443"
    vision: str = "http://ms02-vision:8000"
    registry: str = "http://ms04-registry:8000"
    secret_directory: Path = Path("/run/workflow")
    qualification: bool = False


class Inspection(BaseModel):
    id: UUID
    owner: UUID
    product: Product
    source: Source
    sha256: str
    result: dict
    created_at: str
    revision: int
    verdict: Verdict | None


class ReviewEvent(BaseModel):
    revision: int
    reviewer: UUID
    payload: dict
    created_at: str


class InspectionDetail(Inspection):
    reviews: list[ReviewEvent]


class QueueEntry(BaseModel):
    inspection_id: UUID
    margin: float
    novelty: float
    review_required: bool


class AnalyticsRecord(BaseModel):
    id: UUID
    product: Product
    source: Source
    created_at: str
    updated_at: str
    revision: int
    verdict: Verdict | None
    defect_type: str | None
    reviewed_at: str | None
    model: str
    model_version: str
    registry_version: int | None
    qualification: str
    decision: str
    above_threshold: bool
    raw_score: float
    image_threshold: float
    inference_ms: float
    width: int
    height: int
    brightness: float
    contrast: float
    red: int
    green: int
    blue: int


class AnalyticsPage(BaseModel):
    records: list[AnalyticsRecord]
    next_after_time: str | None
    next_after_id: str | None


class VideoSessionRequest(BaseModel):
    session_id: Annotated[str, Field(pattern=r"^[0-9a-f]{16}$")]


class VideoSession(BaseModel):
    session_id: str
    owner: UUID
    origin: Literal["simulation", "physical_unverified"]
    source_declared: str
    declared_product: str | None
    started_at: str
    ended_at: str
    end_reason: str
    frames_processed: int
    frames_dropped: int
    unique_tracks: int
    exits: int
    record_sha256: str
    chain_head: str
    detector_sha256: str
    tracker: str
    policy_version: str
    persisted_at: str
    fetched_from: str
    counts: dict
    abstentions: dict
    analyses: dict
    provenance: dict
    conformity_claimed: Literal[False]
    scope: str


class VideoSessionDetail(VideoSession):
    tracks: list[dict]
    events: list[dict]
    events_truncated: int


class RecoverableSession(BaseModel):
    session_id: str
    ended_at: str
    origin: Literal["simulation", "physical_unverified"]
    end_reason: str
    frames_processed: int
    unique_tracks: int
    record_sha256: str


class RecoverReport(BaseModel):
    recovered: list[str]
    already_persisted: int
    failed: list[dict]


class VideoEvent(BaseModel):
    session_id: str
    seq: int
    type: str
    track_id: int | None
    label: str | None
    frame: int | None
    detail: dict
    origin: Literal["simulation", "physical_unverified"]
    persisted_at: str


class VideoEventPage(BaseModel):
    events: list[VideoEvent]
    next_after_time: str | None
    next_after_id: str | None
    next_after_seq: int | None


class Export(BaseModel):
    format: str
    annotations: list[dict]


def exclusions(path: Path):
    blocked = frozenset(path.read_text(encoding="ascii").splitlines())
    if not blocked or any(not re.fullmatch(r"[a-f0-9]{64}", value) for value in blocked):
        raise ValueError("Expected a nonempty SHA-256 exclusion file")
    return blocked


async def read_png(request):
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "image/png":
        raise WorkflowError("expected_png", 415)
    declared = request.headers.get("content-length")
    if declared is not None and (not declared.isascii() or not declared.isdecimal() or len(declared) > 16):
        raise WorkflowError("invalid_content_length", 400)
    if declared is not None and int(declared) > MAX_IMAGE_BYTES:
        raise WorkflowError("invalid_image_size", 413)
    image = bytearray()
    try:
        async with timeout(10):
            async for chunk in request.stream():
                if len(image) + len(chunk) > MAX_IMAGE_BYTES:
                    raise WorkflowError("invalid_image_size", 413)
                image.extend(chunk)
    except TimeoutError:
        raise WorkflowError("upload_timeout", 408) from None
    return bytes(image)


def create_app(settings: Settings | None = None, *, tokens=None, authority=None, clients=None):
    config = settings or Settings()
    tokens = tokens or TokenVerifier(config.issuer, config.jwks, Audience.INSPECTIONS)
    bearer = HTTPBearer(auto_error=False, bearerFormat="JWT")
    submissions = BoundedSemaphore(4)
    registry = new_registry()
    telemetry = InspectionTelemetry(registry)

    @asynccontextmanager
    async def lifespan(app):
        app.state.blocked = exclusions(config.excluded_hashes)
        app.state.store = Store(config.database)
        app.state.authority = authority or SessionAuthority(
            config.authority, config.secret_directory / "ca.pem", config.secret_directory / MS01_INTROSPECTION_CLIENT,
            MS01_INTROSPECTION_CLIENT, "inspection-introspection",
        )
        app.state.clients = clients or WorkflowClients(
            config.auth, config.vision, config.registry, config.secret_directory,
        )
        yield

    app = FastAPI(title="VisionQuality AI 360 MS01 Inspection", version="0.1.0", lifespan=lifespan, redoc_url=None,
                  max_body_size=MAX_IMAGE_BYTES)

    @app.middleware("http")
    async def private_response(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(WorkflowError)
    @app.exception_handler(AuthorityError)
    async def workflow_error(_request, exc):
        telemetry.errors.inc(code=getattr(exc, "code", "other"))
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
        return JSONResponse({"code": exc.code}, status_code=exc.status, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, _exc):
        return JSONResponse({"code": "invalid_request"}, status_code=422)

    @app.exception_handler(sqlite3.OperationalError)
    async def database_error(_request, _exc):
        return JSONResponse({"code": "inspection_storage_unavailable"}, status_code=503)

    def require(permission):
        def check(credential: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
            if credential is None:
                raise WorkflowError("invalid_access_token", 401)
            try:
                principal = tokens.verify(credential.credentials)
            except InvalidAccessToken:
                raise WorkflowError("invalid_access_token", 401) from None
            if permission not in principal.permissions or principal.kind != PrincipalType.USER:
                raise WorkflowError("insufficient_permissions", 403)
            return principal, credential.credentials
        return check

    def machine(permission):
        def check(credential: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
            if credential is None:
                raise WorkflowError("invalid_access_token", 401)
            try:
                principal = tokens.verify(credential.credentials)
            except InvalidAccessToken:
                raise WorkflowError("invalid_access_token", 401) from None
            if permission not in principal.permissions or principal.kind != PrincipalType.SERVICE:
                raise WorkflowError("insufficient_permissions", 403)
            return principal
        return check

    read = Depends(require("inspections:read"))
    analytics = Depends(machine(INSPECTION_ANALYTICS))
    submit = Depends(require(INSPECTION_CREATE))
    review = Depends(require(INSPECTION_REVIEW))
    export = Depends(require(INSPECTION_EXPORT))

    def check_source(source):
        if source == "qualification" and not config.qualification:
            raise WorkflowError("source_disabled", 403)

    def visible(actor):
        subject, _ = actor
        return str(subject.subject), INSPECTION_REVIEW in subject.permissions

    def create(request, actor, key, product, source, data):
        check_source(source)
        principal, token = actor
        owner, state = str(principal.subject), request.app.state

        def authorize():
            state.authority.require(token, INSPECTION_CREATE)

        info = inspect_image(data)
        if info.sha256 in state.blocked or info.pixels_sha256 in state.blocked:
            raise WorkflowError("evaluation_image_excluded", 422)
        authorize()
        previous = state.store.existing(owner, key, product, source, info.sha256)
        if previous is not None:
            return previous, False
        result = state.clients.inspect(product, data, info)
        return state.store.record(owner, key, product, source, info, data, result, authorize)

    def verified_video_record(record, owner):
        """MS01 re-checks what MS02 returned: shape, scope, no conformity claim, owner, and the canonical SHA-256 of the record."""
        try:
            body = {k: v for k, v in record.items() if k != "record_sha256"}
            digest = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
            valid = (record["record_version"] == 1 and digest == record["record_sha256"] and record["owner"] == owner and record["conformity_claimed"] is False
                     and record["scope"] == "experimental_not_qualified" and record["origin"] in ("simulation", "physical_unverified") and record["provenance"]["images_kept"] is False
                     and re.fullmatch(r"[0-9a-f]{64}", record["chain_head"]) and re.fullmatch(r"[0-9a-f]{16}", record["session_id"]))
        except (KeyError, TypeError, ValueError, AttributeError):
            valid = False
        if not valid:
            raise WorkflowError("invalid_video_session_provenance", 503)

    @app.get("/health/live")
    def live():
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready(request: Request):
        with request.app.state.store.connect() as db:
            db.execute("SELECT 1 FROM inspections LIMIT 1").fetchone()
        return {"status": "ok"}

    @app.post("/v1/inspections", response_model=Inspection, status_code=201, responses={200: {"model": Inspection}},
              openapi_extra={"requestBody": {"required": True, "content": {
                  "image/png": {"schema": {"type": "string", "format": "binary"}},
              }}})
    async def inspect(request: Request, response: Response, product: Product, source: Source,
                      key: Annotated[str, Header(alias="Idempotency-Key", pattern=r"^[A-Za-z0-9._-]{8,96}$")],
                      actor=submit):
        if not submissions.acquire(blocking=False):
            raise WorkflowError("inspection_capacity_reached", 503)
        try:
            raw = await read_png(request)
            item, created = await run_in_threadpool(create, request, actor, key, product, source, raw)
        finally:
            submissions.release()
        response.status_code = 201 if created else 200
        telemetry.inspection(item, created)
        return item

    def persist_one(state, owner, token, session_id):
        state.authority.require(token, INSPECTION_CREATE)  # the human session must still be active (MS07 introspection)
        stored = state.store.video_existing(owner, session_id)
        if stored is not None:  # a replay never needs MS02 again (it may have restarted): the stored record is the answer
            return stored, False
        record = state.clients.video_session(session_id)
        if record.get("owner") != owner:
            raise WorkflowError("video_session_not_found", 404)  # another user's session looks like an unknown one
        verified_video_record(record, owner)
        return state.store.record_video(owner, record, "ms02-vision", lambda: state.authority.require(token, INSPECTION_CREATE))

    @app.post("/v1/video-sessions", response_model=VideoSessionDetail, status_code=201, responses={200: {"model": VideoSessionDetail}})
    async def persist_video(request: Request, response: Response, body: VideoSessionRequest, actor=submit):
        """Persist a CLOSED tracking session. The record is fetched from MS02 (service identity) and bound to the caller: a client cannot forge one."""
        principal, token = actor
        item, created = await run_in_threadpool(persist_one, request.app.state, str(principal.subject), token, body.session_id)
        response.status_code = 201 if created else 200
        return item

    def recoverable_for(state, owner):
        persisted = state.store.video_ids(owner)
        return [row for row in state.clients.video_sessions_of(owner) if row.get("session_id") not in persisted and row.get("origin") in ("simulation", "physical_unverified")]

    @app.get("/v1/video-sessions/recoverable", response_model=list[RecoverableSession])
    def recoverable(request: Request, actor=submit):
        """The caller's OWN closed sessions that MS02 still holds but MS01 has not stored (after a disconnect or an incident)."""
        principal, token = actor
        request.app.state.authority.require(token, INSPECTION_CREATE)
        return recoverable_for(request.app.state, str(principal.subject))

    @app.post("/v1/video-sessions/recover", response_model=RecoverReport)
    def recover(request: Request, actor=submit):
        """Persist every recoverable session of the caller, one by one, through the SAME verified path as a normal persistence (at most 20)."""
        principal, token = actor
        state, owner = request.app.state, str(principal.subject)
        state.authority.require(token, INSPECTION_CREATE)
        report = {"recovered": [], "already_persisted": len(state.store.video_ids(owner)), "failed": []}
        for row in recoverable_for(state, owner)[:20]:
            try:
                persist_one(state, owner, token, row["session_id"])
                report["recovered"].append(row["session_id"])
            except WorkflowError as error:
                report["failed"].append({"session_id": row["session_id"], "code": error.code})
        return report

    @app.get("/v1/video-sessions", response_model=list[VideoSession])
    def video_history(request: Request, limit: Annotated[int, Query(ge=1, le=100)] = 30, offset: Annotated[int, Query(ge=0, le=10000)] = 0,
                      origin: Literal["simulation", "physical_unverified"] | None = None, actor=read):
        return request.app.state.store.video_history(*visible(actor), limit, offset, origin)

    @app.get("/v1/video-sessions/{session_id}", response_model=VideoSessionDetail)
    def video_detail(request: Request, session_id: Annotated[str, PathParam(pattern=r"^[0-9a-f]{16}$")], actor=read):
        return request.app.state.store.video_detail(session_id, *visible(actor))

    @app.get("/v1/inspections", response_model=list[Inspection])
    def history(request: Request, limit: Annotated[int, Query(ge=1, le=100)] = 30,
                offset: Annotated[int, Query(ge=0, le=10000)] = 0, actor=read):
        return request.app.state.store.history(*visible(actor), limit, offset)

    @app.get("/v1/inspections/{inspection_id}", response_model=InspectionDetail)
    def detail(request: Request, inspection_id: UUID, actor=read):
        return request.app.state.store.detail(str(inspection_id), *visible(actor))

    @app.get("/v1/inspections/{inspection_id}/image", response_class=Response)
    def image(request: Request, inspection_id: UUID, actor=read):
        return Response(request.app.state.store.image(str(inspection_id), *visible(actor)), media_type="image/png",
                        headers={"X-Content-Type-Options": "nosniff", "Content-Disposition": "attachment"})

    @app.get("/v1/inspections/{inspection_id}/heatmap", response_class=Response)
    def heatmap(request: Request, inspection_id: UUID, actor=read):
        asset = request.app.state.store.heatmap(str(inspection_id), *visible(actor))
        return Response(asset["png"], media_type="image/png", headers={
            "X-Artifact-SHA256": asset["image_sha256"], "X-Model-SHA256": asset["model_sha256"],
            "X-Model-Registry-Version": str(asset["registry_version"]), "X-Content-Type-Options": "nosniff",
        })

    @app.post("/v1/inspections/{inspection_id}/reviews", response_model=ReviewEvent, status_code=201)
    def annotate(request: Request, inspection_id: UUID, body: Review, actor=review):
        subject, token = actor
        state = request.app.state
        event = state.store.review(str(inspection_id), str(subject.subject), body,
                                   lambda: state.authority.require(token, INSPECTION_REVIEW))
        telemetry.review(body.verdict)
        return event

    @app.get("/v1/active-learning/candidates", response_model=list[QueueEntry])
    def candidates(request: Request, product: Product, source: Source = "operational",
                   limit: Annotated[int, Query(ge=1, le=50)] = 20, actor=review):
        check_source(source)
        request.app.state.authority.require(actor[1], INSPECTION_REVIEW)
        return request.app.state.store.queue(product, source, limit, request.app.state.blocked)

    @app.get("/v1/analytics/records", response_model=AnalyticsPage)
    def analytics_records(request: Request, limit: Annotated[int, Query(ge=1, le=500)] = 200,
                          after_time: Annotated[str, Query(pattern=r"^[0-9T:.+-]{0,40}$")] = "",
                          after_id: Annotated[str, Query(pattern=r"^[0-9a-f-]{0,36}$")] = "",
                          product: Product | None = None, source: Source | None = None, _actor=analytics):
        records = request.app.state.store.analytics(after_time, after_id, limit, product, source)
        last = records[-1] if records else None
        return {"records": records, "next_after_time": last and last["updated_at"],
                "next_after_id": last and last["id"]}

    @app.get("/v1/analytics/video-events", response_model=VideoEventPage)
    def analytics_video_events(request: Request, limit: Annotated[int, Query(ge=1, le=500)] = 200,
                               after_time: Annotated[str, Query(pattern=r"^[0-9T:.+-]{0,40}$")] = "",
                               after_id: Annotated[str, Query(pattern=r"^[0-9a-f]{0,16}$")] = "", after_seq: Annotated[int, Query(ge=0)] = 0,
                               origin: Literal["simulation", "physical_unverified"] | None = None, _actor=analytics):
        """Video events for MS05, simulation and physical inspections kept apart by `origin`; no owner, no image."""
        events = request.app.state.store.video_events(after_time, after_id, after_seq, limit, origin)
        last = events[-1] if events else None
        return {"events": events, "next_after_time": last and last["persisted_at"], "next_after_id": last and last["session_id"], "next_after_seq": last and last["seq"]}

    @app.get("/v1/annotation-exports", response_model=Export)
    def annotations(request: Request, response: Response, product: Product, source: Source = "operational",
                    limit: Annotated[int, Query(ge=1, le=100)] = 50, actor=export):
        check_source(source)
        response.headers["Content-Disposition"] = 'attachment; filename="inspection-annotations-v1.json"'
        state = request.app.state
        return {"format": "vq360-inspection-annotations-v1",
                "annotations": state.store.export(product, source, limit, state.blocked,
                                                  lambda: state.authority.require(actor[1], INSPECTION_EXPORT))}

    install_metrics(app, version=app.version, registry=registry)  # last: the outermost middleware
    return app
