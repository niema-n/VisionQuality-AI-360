"""Standalone FastAPI surface for transient model inference."""

from asyncio import timeout
from contextlib import asynccontextmanager
from threading import BoundedSemaphore
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Path, Query, Request, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware
from vq360_jwt_contract import Audience, InvalidAccessToken
from vq360_jwt_contract.jwks import TokenVerifier
from vq360_observability import install_metrics, new_registry

from . import telemetry as telemetry_state
from .application import Vision
from .domain import Decision, Product, Qualification, VisionError
from .live import stream_frames
from .model_store import ModelStore, configure_cpu
from .settings import Settings
from .telemetry import VisionTelemetry


class ErrorResponse(BaseModel):
    code: str


class ModelResponse(BaseModel):
    product: Product
    model: Literal["patchcore", "padim"]
    model_version: str
    registry_name: str | None
    registry_version: int | None
    l07_run_id: str
    gold_version: str
    image_threshold: float
    pixel_threshold: float | None
    qualification: Qualification
    available: bool


class Region(BaseModel):
    area_px: int
    bbox_xyxy: tuple[int, int, int, int]
    centroid_xy: tuple[float, float]


class Geometry(BaseModel):
    affected_fraction: float
    region_count: int
    largest_region_area_px: int
    regions: list[Region]
    regions_truncated: bool


class AnalysisResponse(ModelResponse):
    raw_score: float
    above_threshold: bool
    decision: Decision
    inference_ms: float
    analysis_ms: float
    width: int
    height: int
    image_mode: Literal["RGB", "L"]
    localization: Literal["available", "unavailable"]
    segmentation: Literal["experimental", "not_qualified"]
    heatmap_png_base64: str | None
    overlay_png_base64: str | None
    mask_png_base64: str | None
    geometry: Geometry | None
    business_severity: Literal["undetermined"]
    defect_type: str


def error(status: int, code: str):
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else None
    return JSONResponse({"code": code}, status_code=status, headers=headers)


async def read_png(request: Request, limit: int) -> bytes:
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "image/png":
        raise VisionError("unsupported_media_type", 415)
    declared = request.headers.get("content-length")
    if declared is not None and (not declared.isascii() or not declared.isdecimal() or len(declared) > 16):
        raise VisionError("invalid_content_length", 400)
    if declared is not None and int(declared) > limit:
        raise VisionError("image_too_large", 413)
    body = bytearray()
    try:
        async with timeout(10):
            async for chunk in request.stream():
                if len(body) + len(chunk) > limit:
                    raise VisionError("image_too_large", 413)
                body.extend(chunk)
    except TimeoutError:
        raise VisionError("image_upload_timeout", 408) from None
    return bytes(body)


class DetectionBox(BaseModel):
    label: str
    confidence: float
    bbox_xyxy: tuple[float, float, float, float]


class DetectionResponse(BaseModel):
    status: Literal["exploratory_not_promoted"]
    promoted: Literal[False]
    weights_sha256: str
    width: int
    height: int
    inference_ms: float
    detections: list[DetectionBox]


def create_app(
    settings: Settings | None = None, *, vision: Vision | None = None, verifier: TokenVerifier | None = None,
    detector=None,
) -> FastAPI:
    config = settings or Settings()
    bearer = HTTPBearer(auto_error=False)
    tokens = verifier or TokenVerifier(config.issuer, config.jwks_url, Audience.VISION)
    active = BoundedSemaphore(config.concurrent_analyses)
    registry = new_registry()
    telemetry = VisionTelemetry(registry)
    telemetry_state.CURRENT = telemetry

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if vision is None:
            configure_cpu(config.cpu_threads)
        if vision is not None:
            app.state.vision = vision
        elif config.registry_origin:
            from .registry_models import GovernedModels, RegistryClient

            client = RegistryClient(config.registry_origin, config.registry_token_origin, config.registry_secret_file)
            app.state.vision = Vision(config, GovernedModels(config.model_dir, client))
        else:
            app.state.vision = Vision(config, ModelStore(config.model_dir, config.cache_entries))
        yield

    app = FastAPI(title="VisionQuality AI 360 MS02", version="0.1.0", lifespan=lifespan, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "ms02-api", "ms02-vision"])

    @app.exception_handler(VisionError)
    async def vision_error(_request: Request, exc: VisionError):
        telemetry.errors.inc(code=exc.code)
        return error(exc.status, exc.code)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, _exc: RequestValidationError):
        telemetry.errors.inc(code="invalid_request")
        return error(422, "invalid_request")

    def permission(required: str):
        def check(credential: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
            if credential is None:
                raise VisionError("invalid_access_token", 401)
            try:
                principal = tokens.verify(credential.credentials)
            except InvalidAccessToken:
                raise VisionError("invalid_access_token", 401) from None
            if required not in principal.permissions:
                raise VisionError("insufficient_permissions", 403)

        return check

    read = Depends(permission("inspections:read"))
    analyze = Depends(permission("inspections:create"))
    auth_errors = {401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}}

    @app.get("/health/live", tags=["health"])
    def live():
        return {"status": "ok"}

    @app.get("/health/ready", tags=["health"], responses={503: {"model": ErrorResponse}})
    def ready(request: Request):
        if not request.app.state.vision.models.ready:
            raise VisionError("models_not_ready", 503)
        return {"status": "ok"}

    @app.get("/v1/models", tags=["models"], dependencies=[read], responses=auth_errors)
    def list_models(request: Request) -> list[ModelResponse]:
        return request.app.state.vision.catalogue()

    @app.post(
        "/v1/products/{product}/analyses", tags=["analyses"], dependencies=[analyze],
        responses={**auth_errors, **{code: {"model": ErrorResponse} for code in (400, 404, 408, 413, 415, 422, 503)}},
        openapi_extra={"requestBody": {"required": True, "content": {
            "image/png": {"schema": {"type": "string", "format": "binary"}},
        }}},
    )
    async def create_analysis(product: Product, request: Request, visuals: bool = True,
                              heatmap_only: bool = False) -> AnalysisResponse:
        if not active.acquire(blocking=False):
            raise VisionError("analysis_capacity_reached", 503)
        try:
            data = await read_png(request, config.max_bytes)
            result = await run_in_threadpool(request.app.state.vision.analyze, product, data, visuals, heatmap_only)
            telemetry.analysis(product, result)
            return result
        finally:
            active.release()

    @app.post("/v1/recognitions", tags=["analyses"], dependencies=[analyze], responses=auth_errors)
    async def recognize_product(request: Request):
        if not active.acquire(blocking=False):
            raise VisionError("analysis_capacity_reached", 503)
        try:
            image = await read_png(request, config.max_bytes)
            return await run_in_threadpool(request.app.state.vision.recognize, image)
        finally:
            active.release()

    streams = BoundedSemaphore(config.live_streams)

    if detector is None and config.detector_dir is not None:
        from .detection import OpenVinoDetector

        detector = OpenVinoDetector(config.detector_dir, config.cpu_threads, config.detector_sha256)
    if detector is not None:  # opt-in, isolated from the anomaly pipeline: no model, threshold or decision is shared
        from time import perf_counter

        import numpy as np

        from .imaging import decode_png
        from .routing import route_image

        @app.post("/v1/detections", tags=["detections"], dependencies=[analyze], responses=auth_errors)
        async def create_detection(request: Request, confidence: float = 0.25) -> DetectionResponse:
            if not 0.05 <= confidence <= 0.95:
                raise VisionError("invalid_confidence", 422)
            if not active.acquire(blocking=False):
                raise VisionError("analysis_capacity_reached", 503)
            try:
                data = await read_png(request, config.max_bytes)

                def run():
                    started = perf_counter()
                    image = decode_png(data, config).convert("RGB")
                    found = detector.detect(np.asarray(image), confidence)
                    boxes = [{"label": d.label, "confidence": d.confidence, "bbox_xyxy": d.bbox_xyxy} for d in found]
                    return {**detector.info(), "width": image.width, "height": image.height,
                            "inference_ms": (perf_counter() - started) * 1000, "detections": boxes}

                result = await run_in_threadpool(run)
                telemetry.detection(result["detections"])
                fields = ("status", "promoted", "weights_sha256", "width", "height", "inference_ms", "detections")
                return DetectionResponse(**{k: result[k] for k in fields})
            finally:
                active.release()

        @app.post("/v1/routings", tags=["detections"], dependencies=[analyze], responses=auth_errors)
        async def create_routing(
            request: Request,
            declared_product: Annotated[str | None, Query(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")] = None,
            confidence: float = 0.25,
        ):
            """Detect, then route each box to a specialised anomaly model or abstain. Never claims conformity."""
            if not 0.05 <= confidence <= 0.95:
                raise VisionError("invalid_confidence", 422)
            if not active.acquire(blocking=False):
                raise VisionError("analysis_capacity_reached", 503)
            try:
                data = await read_png(request, config.max_bytes)

                def run():
                    image = decode_png(data, config).convert("RGB")
                    found = [{"label": d.label, "confidence": d.confidence, "bbox_xyxy": d.bbox_xyxy}
                             for d in detector.detect(np.asarray(image), confidence)]
                    vision = request.app.state.vision
                    catalogue = {m["product"]: m for m in vision.catalogue()}
                    routed = route_image(image, found, declared_product=declared_product, catalogue=catalogue,
                                         analyze=lambda product, crop: vision.analyze(product, crop, False))
                    info = {k: v for k, v in detector.info().items() if k in ("status", "promoted", "weights_sha256")}
                    return {**routed, **info, "width": image.width, "height": image.height}

                return await run_in_threadpool(run)
            finally:
                active.release()

    @app.websocket("/v1/live")
    async def live_inspection(socket: WebSocket):
        await stream_frames(socket, config, tokens, active, streams)

    if detector is not None:  # video tracking needs the opt-in exploratory detector, like /v1/detections
        from vq360_jwt_contract import PrincipalType as Kind

        from .live_tracking import REGISTRY, stream_tracking

        def machine_read(credential: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
            """Closed video-session records: MS01's service identity only (never a human token; not on the gateway)."""
            if credential is None:
                raise VisionError("invalid_access_token", 401)
            try:
                principal = tokens.verify(credential.credentials)
            except InvalidAccessToken:
                raise VisionError("invalid_access_token", 401) from None
            # MS01's service identity holds `inspections:create` (not read)
            if principal.kind != Kind.SERVICE or "inspections:create" not in principal.permissions:
                raise VisionError("insufficient_permissions", 403)

        REGISTRY.configure(config.spool_dir)

        @app.get("/v1/video-sessions", tags=["video"], dependencies=[Depends(machine_read)], responses=auth_errors)
        def video_sessions_of(owner: Annotated[str, Query(pattern=r"^[0-9a-f-]{36}$")]):
            """Closed sessions of one owner, for MS01 recovery (service identity only)."""
            return REGISTRY.for_owner(owner)

        @app.get("/v1/video-sessions/{session_id}", tags=["video"], dependencies=[Depends(machine_read)],
                 responses=auth_errors)
        def video_session(session_id: Annotated[str, Path(pattern=r"^[0-9a-f]{16}$")]):
            record = REGISTRY.get(session_id)
            if record is None:
                raise VisionError("video_session_not_found", 404)
            return record

        @app.websocket("/v1/live/tracking")
        async def live_tracking(socket: WebSocket):
            await stream_tracking(socket, config, tokens, active, streams, detector)

    registry.gauge_callback(
        "vq360_vision_models_ready", "1 when the anomaly models are loaded and governed.",
        lambda: float(bool(getattr(getattr(getattr(app.state, "vision", None), "models", None), "ready", False))),
    )
    install_metrics(app, version=app.version, registry=registry)  # last: the outermost middleware
    return app
