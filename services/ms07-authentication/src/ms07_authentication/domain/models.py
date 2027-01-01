"""Authentication entities and authorization vocabulary."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from vq360_jwt_contract import RESOURCE_AUDIENCES as RESOURCE_AUDIENCES
from vq360_jwt_contract import SERVICE_SCOPES as SERVICE_SCOPES
from vq360_jwt_contract import Audience as Audience
from vq360_jwt_contract import Principal as Principal
from vq360_jwt_contract import PrincipalType as PrincipalType


class Role(StrEnum):
    """Human account roles assignable by an administrator."""

    ADMIN = "admin"
    OPERATOR = "operator"
    DATA_ENGINEER = "data_engineer"
    ML_ENGINEER = "ml_engineer"
    QUALITY_MANAGER = "quality_manager"
    VIEWER = "viewer"


@dataclass
class Account:
    """Human account or individually provisioned technical credential."""

    id: UUID
    username: str
    password_hash: str
    kind: PrincipalType
    role: Role | None
    service_audience: Audience | None
    service_scopes: list[str] | None
    created_at: datetime
    disabled_at: datetime | None = None


@dataclass
class LoginSession:
    """One refresh-token family with an absolute expiration."""

    id: UUID
    account_id: UUID
    audience: Audience
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None = None


@dataclass
class RefreshCredential:
    """Fingerprint and consumption state of one refresh credential."""

    fingerprint: str
    session_id: UUID
    consumed_at: datetime | None = None


@dataclass
class LoginBucket:
    """Durable fixed window tracking failed authentications."""

    key: str
    expires_at: datetime
    failures: int = 0


@dataclass
class AuditEvent:
    """Security event with identifiers only."""

    id: int
    at: datetime
    event: str
    actor_id: UUID | None = None
    target_id: UUID | None = None
    session_id: UUID | None = None


@dataclass
class ApiKey:
    """Fingerprint-only record of one API key of a technical identity (the secret is never stored)."""

    id: UUID
    account_id: UUID
    prefix: str
    fingerprint: str
    scopes: list[str]
    created_at: datetime
    expires_at: datetime
    created_by: UUID
    revoked_at: datetime | None = None
    rotated_from: UUID | None = None
    last_used_at: datetime | None = None
