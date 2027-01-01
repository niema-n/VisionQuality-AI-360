"""FastAPI adapters for human sessions, technical tokens and administration."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from ms07_authentication.api.schemas import (
    AccessTokenResponse,
    AccountResponse,
    ApiKeyCreatedResponse,
    ApiKeyResponse,
    ApiKeyTokenRequest,
    AuditResponse,
    ChangePasswordRequest,
    ChangeRoleRequest,
    CreateApiKeyRequest,
    CreateUserRequest,
    ErrorResponse,
    InspectionIntrospectionRequest,
    IntrospectionRequest,
    IntrospectionResponse,
    LoginRequest,
    ModelIntrospectionRequest,
    ProfileResponse,
    QualityIntrospectionRequest,
    RefreshRequest,
    RotateApiKeyRequest,
    ServiceTokenRequest,
    SessionResponse,
    TokenPairResponse,
)
from ms07_authentication.application.authentication import Authentication
from ms07_authentication.domain.errors import Forbidden, Unauthenticated
from ms07_authentication.domain.models import Account, ApiKey, Audience, AuditEvent, LoginSession, Principal, Role

_bearer = HTTPBearer(auto_error=False, bearerFormat="JWT")
_error_model = {"model": ErrorResponse}
_credentials_error = {
    **_error_model, "description": "Invalid credentials, token or session",
    "headers": {"WWW-Authenticate": {"schema": {"type": "string"}}},
}
_rate_error = {
    **_error_model, "description": "Login attempt limit reached",
    "headers": {"Retry-After": {"schema": {"type": "integer", "minimum": 1}}},
}
_protected = {401: _credentials_error}
_admin = {**_protected, 403: _error_model}

router = APIRouter(prefix="/v1", responses={422: _error_model, 503: _error_model})
authority_router = APIRouter(prefix="/v1/internal", responses={422: _error_model, 503: _error_model})


def _auth(request: Request) -> Authentication:
    return request.app.state.authentication


def _principal(
    request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    if credentials is None:
        raise Unauthenticated("Bearer access token required")
    return request.app.state.verifier.verify(credentials.credentials, Audience.AUTH)


def _peer(request: Request) -> str:
    return request.client.host if request.client is not None else "unknown"


Auth = Annotated[Authentication, Depends(_auth)]
Actor = Annotated[Principal, Depends(_principal)]
Offset = Annotated[int, Query(ge=0, le=100000)]
Limit = Annotated[int, Query(ge=1, le=100)]


@router.post("/auth/login", tags=["authentication"], responses={401: _credentials_error, 429: _rate_error})
def login(body: LoginRequest, request: Request, auth: Auth) -> TokenPairResponse:
    """Authenticate a human and open an audience-bound session."""
    result = auth.login(body.username, body.password.get_secret_value(), _peer(request), body.audience)
    return TokenPairResponse.model_validate(result)


@router.post("/auth/refresh", tags=["authentication"], responses=_protected)
def refresh(body: RefreshRequest, auth: Auth) -> TokenPairResponse:
    """Rotate a refresh token and issue a new access token."""
    return TokenPairResponse.model_validate(auth.refresh(body.refresh_token))


@router.post(
    "/auth/service-tokens", tags=["authentication"], responses={401: _credentials_error, 429: _rate_error},
)
def service_token(body: ServiceTokenRequest, request: Request, auth: Auth) -> AccessTokenResponse:
    """Issue an access token for a provisioned technical identity."""
    token, ttl = auth.service_token(body.client_id, body.client_secret.get_secret_value(), _peer(request))
    return AccessTokenResponse(access_token=token, expires_in=ttl)


@router.post(
    "/auth/api-key-tokens", tags=["authentication"], responses={401: _credentials_error, 429: _rate_error},
)
def api_key_token(body: ApiKeyTokenRequest, request: Request, auth: Auth) -> AccessTokenResponse:
    """Exchange an API key of a technical identity for a short-lived scoped access token."""
    token, ttl = auth.api_key_token(body.api_key.get_secret_value(), _peer(request))
    return AccessTokenResponse(access_token=token, expires_in=ttl)


def _created(key: ApiKey, secret: str) -> ApiKeyCreatedResponse:
    return ApiKeyCreatedResponse(**ApiKeyResponse.model_validate(key).model_dump(), api_key=secret)


@router.post(
    "/api-keys", tags=["administration"], status_code=status.HTTP_201_CREATED, response_model=ApiKeyCreatedResponse,
    responses={**_admin, 404: _error_model, 409: _error_model},
)
def create_api_key(body: CreateApiKeyRequest, principal: Actor, auth: Auth) -> ApiKeyCreatedResponse:
    """Create an API key for a technical identity. The secret is shown once."""
    return _created(*auth.create_api_key(principal, body.account_id, body.scopes, body.ttl_days))


@router.get("/api-keys", tags=["administration"], response_model=list[ApiKeyResponse], responses=_admin)
def api_keys(
    principal: Actor, auth: Auth, account_id: UUID | None = None, offset: Offset = 0, limit: Limit = 50,
) -> list[ApiKey]:
    """List API key metadata without any secret."""
    return auth.list_api_keys(principal, account_id, offset, limit)


@router.post(
    "/api-keys/{key_id}/rotation", tags=["administration"], response_model=ApiKeyCreatedResponse,
    responses={**_admin, 404: _error_model, 409: _error_model},
)
def rotate_api_key(key_id: UUID, body: RotateApiKeyRequest, principal: Actor, auth: Auth) -> ApiKeyCreatedResponse:
    """Replace a key; the old one stops working after the grace period."""
    return _created(*auth.rotate_api_key(principal, key_id, body.grace_seconds, body.ttl_days))


@router.delete(
    "/api-keys/{key_id}", tags=["administration"], status_code=status.HTTP_204_NO_CONTENT,
    responses={**_admin, 404: _error_model},
)
def revoke_api_key(key_id: UUID, principal: Actor, auth: Auth) -> Response:
    """Revoke an API key immediately."""
    auth.revoke_api_key(principal, key_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _require_tls(request: Request) -> None:
    if request.url.scheme != "https":
        raise Forbidden("TLS is required")


@authority_router.post(
    "/service-tokens", tags=["session authority"], responses={**_admin, 429: _rate_error},
)
def authority_token(body: ServiceTokenRequest, request: Request, auth: Auth) -> AccessTokenResponse:
    """Issue a short-lived JWT for a dedicated session authority caller."""
    _require_tls(request)
    token, ttl = auth.service_token(
        body.client_id, body.client_secret.get_secret_value(), _peer(request), authority=True,
    )
    return AccessTokenResponse(access_token=token, expires_in=ttl)


@authority_router.post(
    "/introspection", tags=["session authority"], responses=_admin, response_model_exclude_none=True,
)
def introspection(
    body: IntrospectionRequest, request: Request, auth: Auth,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> IntrospectionResponse:
    """Return only active session status and current dataset write authorization."""
    _require_tls(request)
    if credentials is None:
        raise Unauthenticated("Bearer access token required")
    verifier = request.app.state.verifier
    service = verifier.verify(credentials.credentials, Audience.MS03_INTROSPECTION)
    token = body.token.get_secret_value()
    try:
        user = verifier.verify(token, Audience.DATASETS)
    except Unauthenticated:
        user = None
    active, allowed = auth.introspect_ms03(service, user)
    if active:
        try:
            verifier.verify(token, Audience.DATASETS)
        except Unauthenticated:
            active = False
    return IntrospectionResponse(active=active, write_allowed=allowed if active else None)


@authority_router.post(
    "/model-introspection", tags=["session authority"], responses=_admin, response_model_exclude_none=True,
)
def model_introspection(
    body: ModelIntrospectionRequest, request: Request, auth: Auth,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> IntrospectionResponse:
    """Check a human MS04 session and its current governance permission."""
    return _operation_introspection(request, credentials, body, Audience.MS04_INTROSPECTION,
                                    Audience.MODELS, auth.introspect_ms04)


@authority_router.post(
    "/inspection-introspection", tags=["session authority"], responses=_admin, response_model_exclude_none=True,
)
def inspection_introspection(
    body: InspectionIntrospectionRequest, request: Request, auth: Auth,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> IntrospectionResponse:
    """Check a human MS01 session and its current inspection permission."""
    return _operation_introspection(request, credentials, body, Audience.MS01_INTROSPECTION,
                                    Audience.INSPECTIONS, auth.introspect_ms01)


@authority_router.post(
    "/quality-introspection", tags=["session authority"], responses=_admin, response_model_exclude_none=True,
)
def quality_introspection(
    body: QualityIntrospectionRequest, request: Request, auth: Auth,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> IntrospectionResponse:
    """Check the MS05 human session and its current quality-management permission."""
    return _operation_introspection(request, credentials, body, Audience.MS05_INTROSPECTION,
                                    Audience.QUALITY, auth.introspect_ms05)


def _operation_introspection(request, credentials, body, machine_audience, audience, check):
    _require_tls(request)
    if credentials is None:
        raise Unauthenticated("Bearer access token required")
    verifier = request.app.state.verifier
    service = verifier.verify(credentials.credentials, machine_audience)
    token = body.token.get_secret_value()
    try:
        user = verifier.verify(token, audience)
    except Unauthenticated:
        user = None
    active, allowed = check(service, user, body.permission)
    if active:
        try:
            verifier.verify(token, audience)
        except Unauthenticated:
            active = False
    return IntrospectionResponse(active=active, write_allowed=allowed if active else None)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT, tags=["authentication"], responses=_protected)
def logout(principal: Actor, auth: Auth) -> Response:
    """Revoke the session identified by the access token."""
    auth.logout(principal)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/auth/profile", tags=["authentication"], responses=_protected)
def profile(principal: Actor, auth: Auth) -> ProfileResponse:
    """Return the caller's profile and current permissions."""
    account, permissions = auth.profile(principal)
    return ProfileResponse(account=AccountResponse.model_validate(account), permissions=permissions)


@router.put(
    "/auth/password", status_code=status.HTTP_204_NO_CONTENT, tags=["authentication"],
    responses={**_protected, 409: _error_model},
)
def change_password(body: ChangePasswordRequest, principal: Actor, auth: Auth) -> Response:
    """Change the caller's password and revoke all of their sessions."""
    auth.change_password(principal, body.current_password.get_secret_value(), body.new_password.get_secret_value())
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/sessions", tags=["sessions"], response_model=list[SessionResponse], responses=_protected)
def sessions(principal: Actor, auth: Auth, offset: Offset = 0, limit: Limit = 50) -> list[LoginSession]:
    """List the caller's sessions."""
    return auth.list_sessions(principal, offset, limit)


@router.delete(
    "/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["sessions"],
    responses={**_protected, 404: _error_model},
)
def revoke_session(session_id: UUID, principal: Actor, auth: Auth) -> Response:
    """Revoke one of the caller's sessions."""
    auth.revoke_session(principal, session_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/users", tags=["administration"], response_model=list[AccountResponse], responses=_admin)
def users(principal: Actor, auth: Auth, offset: Offset = 0, limit: Limit = 50) -> list[Account]:
    """List human and technical accounts."""
    return auth.list_users(principal, offset, limit)


@router.post(
    "/users", tags=["administration"], status_code=status.HTTP_201_CREATED, response_model=AccountResponse,
    responses={**_admin, 409: _error_model},
)
def create_user(body: CreateUserRequest, principal: Actor, auth: Auth) -> Account:
    """Create a human account with the viewer role."""
    return auth.create_user(principal, body.username, body.password.get_secret_value())


@router.get("/roles", tags=["administration"], responses=_admin)
def roles(principal: Actor, auth: Auth) -> dict[Role, list[str]]:
    """List the role-to-permission catalog."""
    return auth.list_roles(principal)


@router.put(
    "/users/{user_id}/role", tags=["administration"], response_model=AccountResponse,
    responses={**_admin, 404: _error_model, 409: _error_model},
)
def set_role(user_id: UUID, body: ChangeRoleRequest, principal: Actor, auth: Auth) -> Account:
    """Replace another human account's role."""
    return auth.set_role(principal, user_id, body.role)


@router.put(
    "/users/{user_id}/disabled", tags=["administration"], response_model=AccountResponse,
    responses={**_admin, 404: _error_model, 409: _error_model},
)
def disable_user(user_id: UUID, principal: Actor, auth: Auth) -> Account:
    """Disable an account and revoke its sessions."""
    return auth.disable_account(principal, user_id)


@router.put(
    "/users/{user_id}/enabled", tags=["administration"], response_model=AccountResponse,
    responses={**_admin, 404: _error_model},
)
def enable_user(user_id: UUID, principal: Actor, auth: Auth) -> Account:
    """Re-enable a disabled account. The user must sign in again."""
    return auth.enable_account(principal, user_id)


@router.get("/security-events", tags=["administration"], response_model=list[AuditResponse], responses=_admin)
def audit(
    principal: Actor, auth: Auth, before: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None, limit: Limit = 50,
) -> list[AuditEvent]:
    """Read security audit entries with cursor pagination."""
    return auth.list_audit(principal, before, limit)
