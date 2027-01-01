"""Public access-token verifier usable without database or signing-key access."""

import base64
import json
import logging
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Self
from uuid import UUID

import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey


class Audience(StrEnum):
    """Resource servers with independently scoped access tokens."""

    AUTH = "vq360-ms07"
    INSPECTIONS = "vq360-ms01"
    VISION = "vq360-ms02"
    DATASETS = "vq360-ms03"
    MODELS = "vq360-ms04"
    QUALITY = "vq360-ms05"
    DIAGNOSTICS = "vq360-ms06"
    MS01_INTROSPECTION = "vq360-ms07-ms01-introspection"
    MS03_INTROSPECTION = "vq360-ms07-ms03-introspection"
    MS04_INTROSPECTION = "vq360-ms07-ms04-introspection"
    MS05_INTROSPECTION = "vq360-ms07-ms05-introspection"


INTROSPECTION_CLIENT = "svc-ms03-publication"
INTROSPECTION_SCOPE = "sessions:introspect:ms03"
INTROSPECTION_SERVICE_TTL = 60
INSPECTION_CREATE = "inspections:create"
INSPECTION_REVIEW = "inspections:review"
INSPECTION_EXPORT = "inspections:export"
INSPECTION_ANALYTICS = "inspections:analytics"
QUALITY_READ = "quality:read"
QUALITY_MANAGE = "quality:manage"
MS05_ANALYTICS_CLIENT = "svc-ms05-analytics"
MS01_INTROSPECTION_CLIENT = "svc-ms01-workflow"
MS01_INTROSPECTION_SCOPE = "sessions:introspect:ms01"
DATASET_WRITE = "datasets:write"
MODEL_PUBLISH = "models:publish"
MODEL_DEPLOY = "models:deploy"
MS04_INTROSPECTION_CLIENT = "svc-ms04-governance"
MS04_INTROSPECTION_SCOPE = "sessions:introspect:ms04"
INTROSPECTION_CLIENTS = {
    Audience.MS01_INTROSPECTION: MS01_INTROSPECTION_CLIENT,
    Audience.MS03_INTROSPECTION: INTROSPECTION_CLIENT,
    Audience.MS04_INTROSPECTION: MS04_INTROSPECTION_CLIENT,
    Audience.MS05_INTROSPECTION: "svc-ms05-quality",
}


RESOURCE_AUDIENCES: dict[str, Audience] = {
    "inspections:read": Audience.INSPECTIONS,
    INSPECTION_CREATE: Audience.INSPECTIONS,
    INSPECTION_REVIEW: Audience.INSPECTIONS,
    INSPECTION_EXPORT: Audience.INSPECTIONS,
    INSPECTION_ANALYTICS: Audience.INSPECTIONS,
    QUALITY_READ: Audience.QUALITY,
    QUALITY_MANAGE: Audience.QUALITY,
    "datasets:read": Audience.DATASETS,
    "datasets:write": Audience.DATASETS,
    "models:read": Audience.MODELS,
    "models:write": Audience.MODELS,
    MODEL_PUBLISH: Audience.MODELS,
    MODEL_DEPLOY: Audience.MODELS,
    "diagnostics:read": Audience.DIAGNOSTICS,
    "diagnostics:create": Audience.DIAGNOSTICS,
    "users:read": Audience.AUTH,
    "users:manage": Audience.AUTH,
    "roles:manage": Audience.AUTH,
    "audit:read": Audience.AUTH,
    INTROSPECTION_SCOPE: Audience.MS03_INTROSPECTION,
    MS01_INTROSPECTION_SCOPE: Audience.MS01_INTROSPECTION,
    MS04_INTROSPECTION_SCOPE: Audience.MS04_INTROSPECTION,
    "sessions:introspect:ms05": Audience.MS05_INTROSPECTION,
}

# Provisioning may only grant these service-to-service permissions.
SERVICE_SCOPES: dict[Audience, frozenset[str]] = {
    Audience.INSPECTIONS: frozenset({"inspections:read", "inspections:create", INSPECTION_ANALYTICS}),
    Audience.VISION: frozenset({"inspections:read", "inspections:create"}),
    Audience.DATASETS: frozenset({"datasets:read", "datasets:write"}),
    Audience.MODELS: frozenset({"models:read", "models:write"}),
    Audience.DIAGNOSTICS: frozenset({"diagnostics:read", "diagnostics:create"}),
    Audience.MS03_INTROSPECTION: frozenset({INTROSPECTION_SCOPE}),
    Audience.MS01_INTROSPECTION: frozenset({MS01_INTROSPECTION_SCOPE}),
    Audience.MS04_INTROSPECTION: frozenset({MS04_INTROSPECTION_SCOPE}),
    Audience.MS05_INTROSPECTION: frozenset({"sessions:introspect:ms05"}),
}


def permission_applies_to(permission: str, audience: Audience) -> bool:
    """Allow existing inspection permissions in the dedicated vision audience."""
    return (RESOURCE_AUDIENCES.get(permission) == audience
            or audience == Audience.VISION and permission in SERVICE_SCOPES[Audience.VISION])


class PrincipalType(StrEnum):
    """Disjoint human and technical identities."""

    USER = "user"
    SERVICE = "service"


@dataclass(frozen=True)
class Principal:
    """Verified access-token identity and authorization claims."""

    subject: UUID
    kind: PrincipalType
    audience: Audience
    permissions: frozenset[str]
    session_id: UUID | None = None


class InvalidAccessToken(Exception):
    """The bearer token fails the public access-token contract."""


MAX_ACCESS_TTL = 300
KEY_ID = re.compile(r"[A-Za-z0-9_-]{43}")
REQUIRED = ("iss", "sub", "aud", "exp", "iat", "nbf", "jti", "principal_type", "permissions")


def access_token_key_id(token: str) -> str:
    """Read a strictly shaped access-token header for key selection."""
    try:
        if len(token) > 8192:
            raise ValueError("Token exceeds the size limit")
        header = jwt.get_unverified_header(token)
        kid = header.get("kid")
        if (
            set(header) != {"alg", "kid", "typ"}
            or header["alg"] != "RS256"
            or header["typ"] != "at+jwt"
            or not isinstance(kid, str)
            or not KEY_ID.fullmatch(kid)
        ):
            raise ValueError("Invalid access-token header")
        return kid
    except (jwt.InvalidTokenError, ValueError, TypeError, RecursionError):
        raise InvalidAccessToken("Invalid access token") from None


def access_token_seconds_left(token: str) -> float:
    """Seconds until the token's own `exp` claim on the wall clock (the clock verifiers use); 0 if unreadable.

    Callers that reuse a service token must check this as well as their monotonic timer: under CPU load the wall
    clock of a WSL2/Hyper-V host runs ahead of the monotonic one, so a timer alone can outlive the token (observed:
    ExpiredSignatureError on a token that its holder still considered valid). Signature is not checked here."""
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return max(0.0, float(claims["exp"]) - time.time())
    except (IndexError, ValueError, TypeError, KeyError, AttributeError):
        return 0.0


def _uuid(value: object) -> UUID:
    if not isinstance(value, str):
        raise ValueError("Expected a UUID string")
    parsed = UUID(value)
    if str(parsed) != value or parsed.version != 4:
        raise ValueError("Expected a canonical v4 UUID")
    return parsed


class AccessTokenVerifier:
    """Verify RS256 access tokens against trusted issuer public keys."""

    def __init__(self, issuer: str, keys: Mapping[str, RSAPublicKey]) -> None:
        self.issuer = issuer
        self._keys = dict(keys)

    @classmethod
    def from_jwks(cls, issuer: str, jwks: dict[str, list[dict[str, str]]]) -> Self:
        """Construct a verifier from JWKS obtained through a trusted configuration."""
        keys: dict[str, RSAPublicKey] = {}
        for item in jwks["keys"]:
            if set(item) != {"kid", "kty", "alg", "use", "n", "e"}:
                raise ValueError("Unexpected signing key parameters")
            kid = item["kid"]
            if not KEY_ID.fullmatch(kid) or kid in keys or (item["kty"], item["alg"], item["use"]) != (
                "RSA", "RS256", "sig",
            ):
                raise ValueError("Invalid or duplicate JWT signing key")
            key = jwt.PyJWK.from_dict(item, algorithm="RS256").key
            if not isinstance(key, RSAPublicKey) or key.key_size < 2048:
                raise ValueError("RS256 requires an RSA public key of at least 2048 bits")
            keys[kid] = key
        if not keys:
            raise ValueError("JWKS contains no signing keys")
        return cls(issuer, keys)

    def has_key(self, key_id: str) -> bool:
        """Report whether this verifier has the selected public key."""
        return key_id in self._keys

    def verify(self, token: str, audience: Audience) -> Principal:
        """Verify the signature, issuer, audience, temporal claims and identity."""
        try:
            kid = access_token_key_id(token)
            claims = jwt.decode(
                token, self._keys[kid], algorithms=["RS256"], issuer=self.issuer, audience=audience.value,
                options={"require": REQUIRED, "strict_aud": True},
            )
            issued, starts, expires = (claims[field] for field in ("iat", "nbf", "exp"))
            if any(type(value) is not int for value in (issued, starts, expires)):
                raise ValueError("Expected integer NumericDate claims")
            if starts != issued or not 0 < expires - issued <= MAX_ACCESS_TTL:
                raise ValueError("Invalid access-token validity window")
            kind = PrincipalType(claims["principal_type"])
            subject = _uuid(claims["sub"])
            _uuid(claims["jti"])
            permissions = claims["permissions"]
            if not isinstance(permissions, list) or len(permissions) > 16 or any(
                not isinstance(permission, str) or not permission_applies_to(permission, audience)
                for permission in permissions
            ) or len(set(permissions)) != len(permissions):
                raise ValueError("Invalid access-token permissions")
            if kind is PrincipalType.USER:
                if audience in INTROSPECTION_CLIENTS:
                    raise ValueError("Technical audience")
                return Principal(subject, kind, audience, frozenset(permissions), _uuid(claims["sid"]))
            if audience in INTROSPECTION_CLIENTS and expires - issued > INTROSPECTION_SERVICE_TTL:
                raise ValueError("Invalid introspection service token validity window")
            if "sid" in claims or not permissions or not set(permissions) <= SERVICE_SCOPES.get(audience, frozenset()):
                raise ValueError("Invalid technical principal")
            return Principal(subject, kind, audience, frozenset(permissions))
        except (jwt.InvalidTokenError, ValueError, TypeError, KeyError, OverflowError, RecursionError) as error:
            # Diagnostic only (no token, no claim values): why verification refused it.
            logging.getLogger("vq360.jwt").warning(
                "access token refused kind=%s audience=%s", type(error).__name__, audience.value
            )
            raise InvalidAccessToken("Invalid access token") from None
