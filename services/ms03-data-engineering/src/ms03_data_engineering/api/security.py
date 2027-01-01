"""Reusable FastAPI dependencies for Bearer authentication and authorization."""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from vq360_jwt_contract import DATASET_WRITE, InvalidAccessToken, Principal, PrincipalType

from ms03_data_engineering.infrastructure.jwks import SigningKeysUnavailable
from ms03_data_engineering.infrastructure.session_authority import AuthorityUnavailable

_bearer = HTTPBearer(scheme_name="BearerAuth", bearerFormat="JWT", auto_error=False)


def _unauthenticated() -> HTTPException:
    return HTTPException(401, "Invalid or missing bearer token", headers={"WWW-Authenticate": "Bearer"})


def authenticated_principal(
    request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    """Return the principal authorized by the configured MS07 issuer."""
    if credentials is not None:
        try:
            return request.app.state.auth_tokens.verify(credentials.credentials)
        except InvalidAccessToken:
            pass
    raise _unauthenticated()


def publication_authorization(
    request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Callable[[], None]:
    """Require a local user JWT and a fresh authoritative write decision at each call."""
    if credentials is None:
        raise _unauthenticated()
    authority = request.app.state.session_authority
    if authority is None or request.url.scheme != "https":
        raise HTTPException(503, "Secure publication listener unavailable")
    token = credentials.credentials

    def verify_locally() -> None:
        try:
            principal = request.app.state.auth_tokens.verify(token)
        except SigningKeysUnavailable:
            raise HTTPException(503, "Session authority unavailable") from None
        except InvalidAccessToken:
            raise _unauthenticated() from None
        if principal.kind != PrincipalType.USER:
            raise _unauthenticated()
        if DATASET_WRITE not in principal.permissions:
            raise HTTPException(403, "Insufficient permission")

    def authorize() -> None:
        verify_locally()
        try:
            active, write_allowed = authority.check(token)
        except AuthorityUnavailable:
            raise HTTPException(503, "Session authority unavailable") from None
        if not active:
            raise _unauthenticated()
        if not write_allowed:
            raise HTTPException(403, "Insufficient permission")
        verify_locally()

    authorize()
    return authorize


def require_permission(permission: str) -> Callable[[Principal], Principal]:
    """Build a reusable authorization dependency around the verified principal."""

    def authorized(principal: Annotated[Principal, Depends(authenticated_principal)]) -> Principal:
        if permission not in principal.permissions:
            raise HTTPException(403, "Insufficient permission")
        return principal

    return authorized
