"""HTTP request and response contracts for MS07."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SecretStr

from ms07_authentication.application.authentication import normalize_username
from ms07_authentication.domain.models import Audience, PrincipalType, Role


def _valid_secret(value: SecretStr) -> SecretStr:
    value.get_secret_value().encode("utf-8")
    return value


Username = Annotated[str, Field(min_length=3, max_length=64), AfterValidator(normalize_username)]
Password = Annotated[SecretStr, Field(min_length=1, max_length=128), AfterValidator(_valid_secret)]
NewPassword = Annotated[SecretStr, Field(min_length=15, max_length=128), AfterValidator(_valid_secret)]


class Input(BaseModel):
    """Reject unexpected fields and redact invalid input values."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class LoginRequest(Input):
    username: Username
    password: Password
    audience: Audience = Audience.AUTH


class ServiceTokenRequest(Input):
    client_id: Username
    client_secret: Password


class IntrospectionRequest(Input):
    token: Annotated[SecretStr, Field(min_length=1, max_length=8192)]


class ModelIntrospectionRequest(IntrospectionRequest):
    permission: Literal["models:publish", "models:deploy"]


class InspectionIntrospectionRequest(IntrospectionRequest):
    permission: Literal["inspections:create", "inspections:review", "inspections:export"]


class QualityIntrospectionRequest(IntrospectionRequest):
    permission: Literal["quality:manage"]


class IntrospectionResponse(BaseModel):
    active: bool
    write_allowed: bool | None = None


class RefreshRequest(Input):
    refresh_token: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{43}$")]


class CreateUserRequest(Input):
    username: Username
    password: NewPassword


class ChangePasswordRequest(Input):
    current_password: Password
    new_password: NewPassword


class ChangeRoleRequest(Input):
    role: Role


class AccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    username: str
    kind: PrincipalType
    role: Role | None
    service_audience: Audience | None
    service_scopes: list[str] | None
    created_at: datetime
    disabled_at: datetime | None


class ProfileResponse(BaseModel):
    account: AccountResponse
    permissions: list[str]


class AccessTokenResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    access_token: str
    expires_in: int
    token_type: Literal["Bearer"] = "Bearer"


class TokenPairResponse(AccessTokenResponse):
    refresh_token: str
    refresh_expires_in: int


class SessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    audience: Audience
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None


class AuditResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    at: datetime
    event: str
    actor_id: UUID | None
    target_id: UUID | None
    session_id: UUID | None


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


class HealthResponse(BaseModel):
    status: Literal["live", "ready"]


class PublicSigningKey(BaseModel):
    kty: Literal["RSA"]
    use: Literal["sig"]
    alg: Literal["RS256"]
    kid: str
    n: str
    e: str


class JWKSResponse(BaseModel):
    keys: list[PublicSigningKey]


class CreateApiKeyRequest(Input):
    account_id: UUID
    scopes: Annotated[list[str], Field(min_length=1, max_length=16)]
    ttl_days: Annotated[int, Field(ge=1, le=90)] = 30


class RotateApiKeyRequest(Input):
    grace_seconds: Annotated[int, Field(ge=0, le=3600)] = 300
    ttl_days: Annotated[int, Field(ge=1, le=90)] = 30


class ApiKeyTokenRequest(Input):
    api_key: Annotated[SecretStr, Field(min_length=20, max_length=128), AfterValidator(_valid_secret)]


class ApiKeyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    account_id: UUID
    prefix: str
    scopes: list[str]
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    rotated_from: UUID | None
    last_used_at: datetime | None


class ApiKeyCreatedResponse(ApiKeyResponse):
    api_key: str
