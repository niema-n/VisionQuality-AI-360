"""FastAPI application assembly for MS07."""

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from alembic.script import ScriptDirectory
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from vq360_observability import install_metrics, new_registry

from ms07_authentication import __version__
from ms07_authentication.api.routes import authority_router, router
from ms07_authentication.api.schemas import ErrorResponse, HealthResponse, JWKSResponse
from ms07_authentication.application.authentication import Authentication, AuthPolicy
from ms07_authentication.configuration.settings import Settings
from ms07_authentication.domain.errors import AuthError, Conflict, Forbidden, NotFound, RateLimited, Unauthenticated
from ms07_authentication.infrastructure.database import Database, migration_config
from ms07_authentication.infrastructure.passwords import ArgonPasswords
from ms07_authentication.infrastructure.signing import SigningKeys
from ms07_authentication.telemetry import AuthTelemetry

_logger = logging.getLogger("vq360.ms07")
_errors = {
    Unauthenticated: (401, "unauthenticated"),
    Forbidden: (403, "forbidden"),
    NotFound: (404, "not_found"),
    Conflict: (409, "conflict"),
    RateLimited: (429, "rate_limited"),
}


def _error(status: int, code: str, message: str, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}}, headers=headers)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Wire the API to its database and signing adapters."""
    settings = settings or Settings()
    keys = SigningKeys(settings.issuer, settings.signing_key_file, settings.previous_public_keys_dir)
    db = Database(settings.database_url())
    revision = ScriptDirectory.from_config(migration_config()).get_current_head()
    if revision is None:
        raise RuntimeError("No MS07 migration found")
    policy = AuthPolicy(
        settings.access_ttl_seconds, settings.refresh_ttl_seconds, settings.login_window_seconds,
        settings.login_account_limit, settings.login_peer_limit,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            db.engine.dispose()

    app = FastAPI(title="VisionQuality AI 360 - MS07 Authentication", version=__version__, lifespan=lifespan)
    app.state.authentication = Authentication(db, ArgonPasswords(), keys, policy)
    app.state.verifier = keys.verifier
    registry = new_registry()
    telemetry = AuthTelemetry(registry, db.engine)

    @app.middleware("http")
    async def prevent_private_response_caching(
        request: Request, call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        response = await call_next(request)
        if request.url.path.startswith("/v1/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(AuthError)
    async def auth_error(_: Request, exc: AuthError) -> JSONResponse:
        status, code = _errors[type(exc)]
        telemetry.errors.inc(code=code)
        headers = {}
        if status == 401:
            headers["WWW-Authenticate"] = "Bearer"
        if isinstance(exc, RateLimited):
            headers["Retry-After"] = str(exc.retry_after)
        return _error(status, code, str(exc), headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, __: RequestValidationError) -> JSONResponse:
        telemetry.errors.inc(code="invalid_request")
        return _error(422, "invalid_request", "Request does not match the API schema")

    @app.exception_handler(SQLAlchemyError)
    async def storage_error(_: Request, __: SQLAlchemyError) -> JSONResponse:
        _logger.error("MS07 database operation failed")
        telemetry.errors.inc(code="storage_unavailable")
        return _error(503, "storage_unavailable", "Authentication storage is unavailable")

    @app.get("/health/live", tags=["health"])
    def live() -> HealthResponse:
        return HealthResponse(status="live")

    @app.get("/health/ready", tags=["health"], response_model=HealthResponse, responses={503: {"model": ErrorResponse}})
    def ready() -> HealthResponse | JSONResponse:
        if db.ready(revision):
            return HealthResponse(status="ready")
        return _error(503, "not_ready", "Database migration is incomplete")

    @app.get("/.well-known/jwks.json", tags=["authentication"], response_model=JWKSResponse)
    def jwks(response: Response) -> dict[str, list[dict[str, str]]]:
        response.headers["Cache-Control"] = "public, max-age=60"
        return keys.jwks

    app.include_router(authority_router if settings.authority_listener else router)
    install_metrics(app, version=__version__, registry=registry)  # last: the outermost middleware
    return app
