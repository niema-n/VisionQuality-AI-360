"""FastAPI endpoints for user-scoped consultations and conversations."""

import sqlite3
from contextlib import asynccontextmanager
from threading import BoundedSemaphore, Lock
from time import perf_counter
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from vq360_jwt_contract import Audience, InvalidAccessToken, PrincipalType
from vq360_jwt_contract.jwks import TokenVerifier
from vq360_observability import install_metrics, new_registry

from .assistant import Assistant, Ollama
from .contracts import (
    MAX_BODY,
    Conversation,
    ConversationDetail,
    ConversationRequest,
    Problem,
    TurnRequest,
    TurnResult,
)
from .settings import Settings
from .store import Store
from .telemetry import AssistantTelemetry
from .tools import BusinessTools
from .transport import Cancellation, Cancelled, current


def create_app(settings=None, *, verifiers=None, model=None, business=None, store=None):
    config = settings or Settings()
    if verifiers is None:
        verifiers = {audience: TokenVerifier(config.issuer, config.jwks, audience)
                     for audience in [Audience.DIAGNOSTICS, *config.origins()]}
    model = model or Ollama(config)
    business = business or BusinessTools(config.origins(), verifiers)
    assistant = Assistant(model, business)
    capacity = BoundedSemaphore(1)
    running: dict[tuple[str, str], Cancellation] = {}
    running_lock = Lock()
    registry = new_registry()
    telemetry = AssistantTelemetry(registry, lambda: len(running))
    bearer = HTTPBearer(auto_error=False, bearerFormat="JWT")

    @asynccontextmanager
    async def lifespan(app):
        app.state.store = store or Store(config.database)
        yield

    app = FastAPI(title="VisionQuality AI 360 MS06 Assistant", version="0.1.0", redoc_url=None, lifespan=lifespan)

    @app.middleware("http")
    async def limits(request, call_next):
        if request.method == "POST":
            lengths = request.headers.getlist("content-length")
            if (len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdecimal()
                    or len(lengths[0]) > 9 or "transfer-encoding" in request.headers):
                return JSONResponse({"code": "content_length_required"}, status_code=411)
            if int(lengths[0]) > MAX_BODY:
                return JSONResponse({"code": "request_too_large"}, status_code=413)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(Problem)
    async def problem(_request, exc):
        telemetry.errors.inc(code=exc.code)
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
        if exc.status in {503, 504}:
            headers = {"Retry-After": "10"}
        return JSONResponse({"code": exc.code}, status_code=exc.status, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def validation(_request, _exc):
        telemetry.errors.inc(code="invalid_request")
        return JSONResponse({"code": "invalid_request"}, status_code=422)

    @app.exception_handler(sqlite3.Error)
    async def database_failure(_request, _exc):
        telemetry.errors.inc(code="history_unavailable")
        return JSONResponse({"code": "history_unavailable"}, status_code=503)

    def require(permission):
        def actor(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
            if credentials is None or len(credentials.credentials) > 8192:
                raise Problem(401, "invalid_access_token")
            try:
                principal = verifiers[Audience.DIAGNOSTICS].verify(credentials.credentials)
            except InvalidAccessToken:
                raise Problem(401, "invalid_access_token") from None
            if principal.kind != PrincipalType.USER or permission not in principal.permissions:
                raise Problem(403, "insufficient_permissions")
            return principal

        return Depends(actor)

    read = require("diagnostics:read")
    write = require("diagnostics:create")

    @app.get("/health/live")
    def live():
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready(request: Request):
        request.app.state.store.ready()
        model.ready()
        return {"status": "ok"}

    @app.get("/v1/conversations", response_model=list[Conversation])
    def conversations(request: Request, principal=read):
        return request.app.state.store.list(str(principal.subject))

    @app.post("/v1/conversations", response_model=Conversation, status_code=201)
    def new_conversation(request: Request, body: ConversationRequest, principal=write):
        return request.app.state.store.create(str(principal.subject), body.title)

    @app.get("/v1/conversations/{conversation_id}", response_model=ConversationDetail)
    def conversation(request: Request, conversation_id: UUID, principal=read):
        return request.app.state.store.history(str(principal.subject), str(conversation_id))

    @app.delete("/v1/conversations/{conversation_id}", status_code=204)
    def delete_conversation(request: Request, conversation_id: UUID, principal=write):
        request.app.state.store.delete(str(principal.subject), str(conversation_id))
        return Response(status_code=204)

    @app.post("/v1/conversations/{conversation_id}/turns", response_model=TurnResult, status_code=201)
    def turn(request: Request, conversation_id: UUID, body: TurnRequest, principal=write):
        history = request.app.state.store
        owner, identifier = str(principal.subject), str(conversation_id)
        revision, context = history.context(owner, identifier)
        grants = business.delegate(principal.subject, request.headers)
        if not capacity.acquire(blocking=False):
            raise Problem(429, "assistant_capacity_reached")
        cancellation = Cancellation()
        with running_lock:
            running[owner, identifier] = cancellation
        marker = current.set(cancellation)
        started = perf_counter()
        try:
            answer = assistant.respond(body, context, grants)
            if cancellation.cancelled:
                raise Cancelled
            history.append(owner, identifier, revision, body.message, answer)
            telemetry.answered(answer, perf_counter() - started)
            return answer
        except Cancelled:
            raise Problem(409, "turn_cancelled") from None
        finally:
            current.reset(marker)
            with running_lock:
                running.pop((owner, identifier), None)
            capacity.release()

    @app.delete("/v1/conversations/{conversation_id}/turns/current", status_code=204)
    def cancel_turn(conversation_id: UUID, principal=write):
        with running_lock:
            cancellation = running.get((str(principal.subject), str(conversation_id)))
        if cancellation is None:
            raise Problem(404, "no_turn_in_progress")
        cancellation.cancel()
        getattr(model, "stop", lambda: None)()
        return Response(status_code=204)

    install_metrics(app, version=app.version, registry=registry)  # last: the outermost middleware
    return app
