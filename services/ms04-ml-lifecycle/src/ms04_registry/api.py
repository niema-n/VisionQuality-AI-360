"""FastAPI surface for MS04 scientific inventory and deployment governance."""

import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from vq360_jwt_contract import (
    MODEL_DEPLOY,
    MODEL_PUBLISH,
    MS04_INTROSPECTION_CLIENT,
    Audience,
    InvalidAccessToken,
    PrincipalType,
)
from vq360_jwt_contract.authority import AuthorityError, SessionAuthority
from vq360_jwt_contract.jwks import TokenVerifier
from vq360_observability import install_metrics, new_registry

from .products import ProductConflict, add_product
from .registry import Registry
from .store import Governance, GovernanceError
from .telemetry import RegistryTelemetry

RunID = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
Environment = Literal["experimental", "production"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MS04_")

    database: Path = Path("/governance/registry.db")
    qualification: bool = False
    issuer: str = "http://127.0.0.1:8107"
    jwks_url: str = "http://ms07-auth:8000/.well-known/jwks.json"
    mlflow_origin: str = "http://mlflow:5000"
    authority_origin: str = "https://ms07-authority:8443"
    authority_ca: Path = Path("/run/secrets/ca.pem")
    authority_secret: Path = Path("/run/secrets/ms04-introspection")

    @field_validator("jwks_url", "issuer")
    @classmethod
    def validate_url(cls, value: str):
        parsed = urlsplit(value)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None
                or parsed.query or parsed.fragment):
            raise ValueError("Expected a configured HTTP(S) URL")
        return value


class Reason(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=3, max_length=240)


class Approval(Reason):
    environment: Environment


class NewProduct(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    code: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")
    name: str = Field(min_length=1, max_length=100)
    origin: Literal["custom", "mvtec_ad"]


class Selection(Reason):
    model_id: RunID
    expected_generation: int = Field(ge=0)


class ErrorBody(BaseModel):
    code: str


class Version(BaseModel):
    id: RunID
    name: str
    version: int
    product: str
    algorithm: str
    sha256: str
    status: Literal["REGISTERED", "EVALUATED", "CANDIDATE", "APPROVED", "DEPLOYED", "RETIRED"]
    fixture: bool
    evidence: dict


class Deployment(BaseModel):
    product: str
    environment: Environment
    generation: int
    model_id: RunID | None
    previous_id: RunID | None
    actor: str
    reason: str
    kind: Literal["deployment", "rollback", "retirement"]
    at: str


class Target(BaseModel):
    id: RunID
    name: str
    version: int
    sha256: str
    algorithm: str
    serving: dict | None = None


class Resolution(BaseModel):
    generation: int
    target: Target | None
    allowed: list[RunID]


class GovernanceEvent(BaseModel):
    action: str
    actor: str
    reason: str
    at: str


def create_app(settings: Settings | None = None, *, registry=None, authority=None, tokens=None):
    config = settings or Settings()
    registry = registry or Registry(config.mlflow_origin)
    tokens = tokens or TokenVerifier(config.issuer, config.jwks_url, Audience.MODELS)
    bearer = HTTPBearer(auto_error=False, bearerFormat="JWT")

    @asynccontextmanager
    async def lifespan(app):
        app.state.store = Governance(config.database, qualification=config.qualification)
        app.state.authority = authority or SessionAuthority(
            config.authority_origin, config.authority_ca, config.authority_secret,
            MS04_INTROSPECTION_CLIENT, "model-introspection",
        )
        yield

    app = FastAPI(title="VisionQuality AI 360 MS04 Registry", version="0.1.0", lifespan=lifespan, redoc_url=None)
    errors = {code: {"model": ErrorBody} for code in (401, 403, 404, 409, 422, 503)}
    metrics_registry = new_registry()
    telemetry = RegistryTelemetry(metrics_registry, app, config.mlflow_origin)

    @app.exception_handler(GovernanceError)
    @app.exception_handler(AuthorityError)
    async def on_governance_error(_request, exc):
        telemetry.errors.inc(code=exc.code)
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
        return JSONResponse({"code": exc.code}, status_code=exc.status, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def on_validation(_request, _exc):
        telemetry.errors.inc(code="invalid_request")
        return JSONResponse({"code": "invalid_request"}, status_code=422)

    @app.exception_handler(sqlite3.OperationalError)
    async def on_database(_request, _exc):
        telemetry.errors.inc(code="governance_unavailable")
        return JSONResponse({"code": "governance_unavailable"}, status_code=503)

    def require(permission, *, human=False):
        def check(credential: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
            if credential is None:
                raise GovernanceError("invalid_access_token", 401)
            try:
                principal = tokens.verify(credential.credentials)
            except InvalidAccessToken:
                raise GovernanceError("invalid_access_token", 401) from None
            if permission not in principal.permissions or human and principal.kind != PrincipalType.USER:
                raise GovernanceError("insufficient_permissions", 403)
            return principal, credential.credentials

        return check

    read = Depends(require("models:read"))
    publish = Depends(require(MODEL_PUBLISH, human=True))
    deploy = Depends(require(MODEL_DEPLOY, human=True))

    @app.get("/health/live", tags=["health"])
    def live():
        return {"status": "ok"}

    @app.get("/health/ready", tags=["health"], responses={503: {"model": ErrorBody}})
    def ready(request: Request):
        if len(request.app.state.store.list()) < 9:
            raise GovernanceError("inventory_not_ready", 503)
        return {"status": "ok"}

    @app.get("/v1/models", dependencies=[read], tags=["models"], responses=errors)
    def catalogue(request: Request) -> list[Version]:
        return request.app.state.store.list()

    @app.get("/v1/models/{model_id}", dependencies=[read], tags=["models"], responses=errors)
    def detail(request: Request, model_id: RunID) -> Version:
        return request.app.state.store.version(model_id)

    @app.get("/v1/models/{model_id}/events", dependencies=[read], tags=["approvals"], responses=errors)
    def events(request: Request, model_id: RunID) -> list[GovernanceEvent]:
        return request.app.state.store.events(model_id)

    @app.post("/v1/models/{model_id}/approvals", response_model=Version, tags=["approvals"], responses=errors)
    def approve(request: Request, model_id: RunID, body: Approval, actor=publish):
        principal, token = actor
        if MODEL_DEPLOY in principal.permissions:
            raise GovernanceError("separation_of_duties", 403)
        return request.app.state.store.approve(
            model_id, body.environment, str(principal.subject), body.reason,
            lambda: request.app.state.authority.require(token, MODEL_PUBLISH),
        )

    @app.post("/v1/models/{model_id}/retirements", response_model=Version, tags=["approvals"], responses=errors)
    def retire(request: Request, model_id: RunID, body: Reason, actor=publish):
        principal, token = actor
        return request.app.state.store.retire(model_id, str(principal.subject), body.reason,
                                              lambda: request.app.state.authority.require(token, MODEL_PUBLISH))

    @app.get("/v1/deployments/{environment}/{product}", dependencies=[read], tags=["deployments"], responses=errors)
    def history(request: Request, environment: Environment, product: str,
                limit: Annotated[int, Query(ge=1, le=100)] = 30) -> list[Deployment]:
        return request.app.state.store.deployments(product, environment)[:limit]

    def selection(request, environment, product, body, actor, rollback):
        principal, token = actor
        return request.app.state.store.select(
            body.model_id, product, environment, body.expected_generation, str(principal.subject), body.reason,
            lambda: request.app.state.authority.require(token, MODEL_DEPLOY), registry.weight, rollback=rollback,
        )

    @app.post("/v1/deployments/{environment}/{product}", tags=["deployments"], responses=errors)
    def select(request: Request, environment: Environment, product: str, body: Selection, actor=deploy) -> Deployment:
        return selection(request, environment, product, body, actor, False)

    @app.post("/v1/deployments/{environment}/{product}/rollbacks", tags=["deployments"], responses=errors)
    def rollback(request: Request, environment: Environment, product: str, body: Selection, actor=deploy) -> Deployment:
        return selection(request, environment, product, body, actor, True)

    @app.get("/v1/products", dependencies=[read], tags=["models"], responses=errors)
    def products(request: Request):
        return request.app.state.store.products()

    @app.post("/v1/products", status_code=201, tags=["models"], responses=errors)
    def register_product(request: Request, body: NewProduct, actor=deploy):
        _, token = actor
        with request.app.state.store.connect(write=True) as db:
            request.app.state.authority.require(token, MODEL_DEPLOY)
            try:
                return add_product(db, body.code, body.name, body.origin)
            except ProductConflict:
                raise GovernanceError("product_conflict", 409) from None
            except ValueError:
                raise GovernanceError("invalid_product", 422) from None

    @app.get("/v1/resolution/{environment}/{product}", dependencies=[read], tags=["deployments"], responses=errors)
    def resolve(request: Request, response: Response, environment: Environment, product: str) -> Resolution:
        response.headers["Cache-Control"] = "no-store"
        return request.app.state.store.resolve(product, environment)

    @app.get("/v1/models/{model_id}/weights", dependencies=[read], tags=["deployments"], responses=errors)
    def weights(request: Request, model_id: RunID) -> Response:
        record = request.app.state.store.weight_record(model_id)
        return Response(registry.weight(record), media_type="application/octet-stream",
                        headers={"Cache-Control": "no-store", "X-Artifact-SHA256": record["sha256"],
                                 "X-Model-Registry-Version": str(record["version"])})

    install_metrics(app, version=app.version, registry=metrics_registry)  # last: the outermost middleware
    return app
