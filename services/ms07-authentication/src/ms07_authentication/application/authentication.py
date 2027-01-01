"""Authentication, credential rotation, account administration and audits."""

import hashlib
import math
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from vq360_jwt_contract import (
    DATASET_WRITE,
    INSPECTION_CREATE,
    INSPECTION_EXPORT,
    INSPECTION_REVIEW,
    INTROSPECTION_CLIENTS,
    INTROSPECTION_SERVICE_TTL,
    MODEL_DEPLOY,
    MODEL_PUBLISH,
    QUALITY_MANAGE,
    permission_applies_to,
)

from ms07_authentication.application.ports import AccessTokens, Passwords, Storage, Transaction
from ms07_authentication.domain.errors import Conflict, Forbidden, NotFound, RateLimited, Unauthenticated
from ms07_authentication.domain.models import (
    SERVICE_SCOPES,
    Account,
    ApiKey,
    Audience,
    AuditEvent,
    LoginBucket,
    LoginSession,
    Principal,
    PrincipalType,
    RefreshCredential,
    Role,
)

USERNAME = re.compile(r"[a-z][a-z0-9_.-]{2,63}", re.ASCII)
# DEP.3A: API keys of technical identities. A key is only ever exchanged for a short-lived scoped JWT.
API_KEY_MAX_ACTIVE = 5
API_KEY_TOKEN_TTL = 300
API_KEY_USES_PER_WINDOW = 60
API_KEY_USE_WINDOW = 60


def normalize_username(value: str) -> str:
    """Normalize and validate a login identifier."""
    username = value.strip().lower()
    if not value.isascii() or not USERNAME.fullmatch(username):
        raise ValueError("Use 3 to 64 ASCII letters, digits, dots, underscores or hyphens")
    return username


@dataclass(frozen=True)
class AuthPolicy:
    """Token lifetimes and persistent login limits."""

    access_ttl: int
    refresh_ttl: int
    window: int
    account_limit: int
    peer_limit: int


@dataclass(frozen=True)
class TokenPair:
    """New access and refresh credentials for a human session."""

    access_token: str
    refresh_token: str
    expires_in: int
    refresh_expires_in: int


def _fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _retry_after(bucket: LoginBucket, limit: int, now: datetime) -> int:
    return max(0, math.ceil((bucket.expires_at - now).total_seconds())) if bucket.failures >= limit else 0


class Authentication:
    """Coordinate authentication and account use cases through adapters."""

    def __init__(self, storage: Storage, passwords: Passwords, tokens: AccessTokens, policy: AuthPolicy) -> None:
        self._storage = storage
        self._passwords = passwords
        self._tokens = tokens
        self._policy = policy

    def _human_token(
        self, tx: Transaction, user: Account, session: LoginSession, now: datetime,
    ) -> TokenPair:
        permissions = self._human_permissions(tx, user, session.audience)
        principal = Principal(user.id, PrincipalType.USER, session.audience, permissions, session.id)
        refresh_token = secrets.token_urlsafe(32)
        tx.insert_refresh(RefreshCredential(_fingerprint(refresh_token), session.id))
        remaining = math.ceil((session.expires_at - now).total_seconds())
        ttl = min(self._policy.access_ttl, remaining)
        return TokenPair(self._tokens.issue(principal, now, ttl), refresh_token, ttl, remaining)

    @staticmethod
    def _human_permissions(tx: Transaction, user: Account, audience: Audience) -> frozenset[str]:
        if user.role is None:
            return frozenset()
        return frozenset(
            permission for permission in tx.permissions(user.role)
            if permission_applies_to(permission, audience)
        )

    def _check_credentials(
        self, tx: Transaction, username: str, password: str, peer: str, kind: PrincipalType,
    ) -> Account | None:
        now = datetime.now(UTC)
        until = now + timedelta(seconds=self._policy.window)
        peer_bucket = tx.login_bucket(f"peer:{_fingerprint(peer)}", now, until)
        now = datetime.now(UTC)
        retry = _retry_after(peer_bucket, self._policy.peer_limit, now)
        if retry:
            raise RateLimited(retry)
        until = now + timedelta(seconds=self._policy.window)
        account_bucket = tx.login_bucket(f"account:{_fingerprint(username)}", now, until)
        now = datetime.now(UTC)
        retry = _retry_after(account_bucket, self._policy.account_limit, now)
        if retry:
            raise RateLimited(retry)
        account = tx.account_by_name(username, lock=True)
        encoded = account.password_hash if account is not None and account.kind == kind else None
        if self._passwords.verify(encoded, password) and account is not None and account.disabled_at is None:
            account_bucket.failures = 0
            if self._passwords.needs_rehash(account.password_hash):
                account.password_hash = self._passwords.hash(password)
            return account
        account_bucket.failures += 1
        peer_bucket.failures += 1
        event = "login_failed"
        if account_bucket.failures == self._policy.account_limit or peer_bucket.failures == self._policy.peer_limit:
            event = "login_limit_reached"
        tx.audit(event, datetime.now(UTC), target=account.id if account is not None else None)
        return None

    def login(self, username: str, password: str, peer: str, audience: Audience) -> TokenPair:
        """Authenticate a human and start a session scoped to one audience."""
        if audience in INTROSPECTION_CLIENTS:
            raise Unauthenticated("Invalid user token audience")
        pair = None
        with self._storage.transaction() as tx:
            account = self._check_credentials(tx, username, password, peer, PrincipalType.USER)
            if account is not None:
                now = datetime.now(UTC)
                expires = now + timedelta(seconds=self._policy.refresh_ttl)
                session = LoginSession(uuid4(), account.id, audience, now, expires)
                tx.insert_session(session)
                pair = self._human_token(tx, account, session, now)
                tx.audit("login_succeeded", now, actor=account.id, session_id=session.id)
        if pair is None:
            raise Unauthenticated("Invalid credentials")
        return pair

    def service_token(self, username: str, password: str, peer: str, *, authority: bool = False) -> tuple[str, int]:
        """Exchange a technical credential for its configured scoped access token."""
        result = None
        with self._storage.transaction() as tx:
            account = self._check_credentials(tx, username, password, peer, PrincipalType.SERVICE)
            if account is not None and account.service_audience is not None and account.service_scopes:
                dedicated = INTROSPECTION_CLIENTS.get(account.service_audience)
                if bool(dedicated) == authority and (not dedicated or account.username == dedicated):
                    principal = Principal(
                        account.id, PrincipalType.SERVICE, account.service_audience, frozenset(account.service_scopes),
                    )
                    now = datetime.now(UTC)
                    ttl = self._policy.access_ttl
                    if dedicated:
                        ttl = min(ttl, INTROSPECTION_SERVICE_TTL)
                    result = self._tokens.issue(principal, now, ttl), ttl
                    tx.audit("service_token_issued", now, actor=account.id)
        if result is None:
            raise Unauthenticated("Invalid credentials")
        return result

    def refresh(self, token: str) -> TokenPair:
        """Rotate a single-use refresh credential, revoking its family on reuse."""
        with self._storage.transaction() as tx:
            pair = self._rotate(tx, _fingerprint(token))
        if pair is None:
            raise Unauthenticated("Invalid refresh token")
        return pair

    def _rotate(self, tx: Transaction, fingerprint: str) -> TokenPair | None:
        credential = tx.refresh(fingerprint)
        session = tx.session(credential.session_id) if credential is not None else None
        if session is None:
            return None
        # Serialize refresh and all revocation paths on the owner row. Reload both
        # records after waiting to observe any committed rotation or revocation.
        account = tx.account(session.account_id, lock=True)
        session = tx.session(session.id)
        credential = tx.refresh(fingerprint)
        now = datetime.now(UTC)
        if (
            account is None or account.disabled_at is not None or session is None or credential is None
            or session.revoked_at is not None or session.expires_at <= now
        ):
            return None
        if credential.consumed_at is not None:
            session.revoked_at = now
            tx.audit("refresh_reuse_detected", now, actor=account.id, session_id=session.id)
            return None
        credential.consumed_at = now
        pair = self._human_token(tx, account, session, now)
        tx.audit("refresh_rotated", now, actor=account.id, session_id=session.id)
        return pair

    def _actor(
        self, tx: Transaction, principal: Principal, permission: str | None = None, *, lock: bool = False,
    ) -> Account:
        if principal.audience != Audience.AUTH:
            raise Unauthenticated("Invalid access token")
        account = self._active_user(tx, principal, lock=lock)
        if permission is not None and (
            permission not in principal.permissions
            or permission not in self._human_permissions(tx, account, Audience.AUTH)
        ):
            raise Forbidden("Insufficient permission")
        return account

    @staticmethod
    def _active_user(tx: Transaction, principal: Principal, *, lock: bool) -> Account:
        if principal.kind != PrincipalType.USER or principal.session_id is None:
            raise Unauthenticated("Invalid access token")
        account = tx.account(principal.subject, lock=lock)
        session = tx.session(principal.session_id)
        if (
            account is None or account.kind != PrincipalType.USER or account.disabled_at is not None
            or session is None or session.account_id != account.id
            or session.audience != principal.audience or session.revoked_at is not None
            or session.expires_at <= datetime.now(UTC)
        ):
            raise Unauthenticated("Inactive account or session")
        return account

    def introspect_ms03(self, service: Principal, user: Principal | None) -> tuple[bool, bool]:
        """Authorize a dedicated technical caller and check the live dataset session."""
        return self._introspect(service, user, Audience.MS03_INTROSPECTION, Audience.DATASETS, DATASET_WRITE)

    def introspect_ms01(self, service: Principal, user: Principal | None, permission: str) -> tuple[bool, bool]:
        """Check current grants for an inspection workflow operation."""
        if permission not in {INSPECTION_CREATE, INSPECTION_REVIEW, INSPECTION_EXPORT}:
            raise Forbidden("Unsupported inspection permission")
        return self._introspect(service, user, Audience.MS01_INTROSPECTION, Audience.INSPECTIONS, permission)

    def introspect_ms04(self, service: Principal, user: Principal | None, permission: str) -> tuple[bool, bool]:
        """Check a current human session and the requested governance privilege."""
        if permission not in {MODEL_DEPLOY, MODEL_PUBLISH}:
            raise Forbidden("Unsupported governance permission")
        return self._introspect(service, user, Audience.MS04_INTROSPECTION, Audience.MODELS, permission)

    def introspect_ms05(self, service: Principal, user: Principal | None, permission: str) -> tuple[bool, bool]:
        """Verify the live quality-management permission for the MS05 caller."""
        if permission != QUALITY_MANAGE:
            raise Forbidden("Unsupported quality permission")
        return self._introspect(service, user, Audience.MS05_INTROSPECTION, Audience.QUALITY, permission)

    def _introspect(
        self, service: Principal, user: Principal | None, technical: Audience, target: Audience, permission: str,
    ) -> tuple[bool, bool]:
        with self._storage.transaction() as tx:
            caller = tx.account(service.subject, lock=True)
            if (
                service.kind != PrincipalType.SERVICE or service.audience != technical
                or service.permissions != SERVICE_SCOPES[technical]
                or caller is None or caller.kind != PrincipalType.SERVICE or caller.disabled_at is not None
                or caller.username != INTROSPECTION_CLIENTS[technical] or caller.service_audience != technical
                or set(caller.service_scopes or []) != service.permissions
            ):
                raise Forbidden("Introspection caller not authorized")
            if user is None or user.audience != target:
                return False, False
            try:
                account = self._active_user(tx, user, lock=True)
            except Unauthenticated:
                return False, False
            return True, permission in user.permissions & self._human_permissions(tx, account, target)

    def profile(self, principal: Principal) -> tuple[Account, list[str]]:
        """Return the active human account and its current role permissions."""
        with self._storage.transaction() as tx:
            account = self._actor(tx, principal)
            return account, tx.permissions(account.role) if account.role is not None else []

    def logout(self, principal: Principal) -> None:
        """Revoke the current session."""
        if principal.session_id is None:
            raise Unauthenticated("Invalid access token")
        self.revoke_session(principal, principal.session_id)

    def list_sessions(self, principal: Principal, offset: int, limit: int) -> list[LoginSession]:
        """List the caller's sessions across all audiences."""
        with self._storage.transaction() as tx:
            self._actor(tx, principal)
            return tx.sessions(principal.subject, offset=offset, limit=limit)

    def revoke_session(self, principal: Principal, session_id: UUID) -> None:
        """Revoke a session owned by the caller."""
        with self._storage.transaction() as tx:
            self._actor(tx, principal, lock=True)
            session = tx.session(session_id)
            if session is None or session.account_id != principal.subject:
                raise NotFound("Session not found")
            if session.revoked_at is None:
                session.revoked_at = datetime.now(UTC)
                tx.audit("session_revoked", session.revoked_at, actor=principal.subject, session_id=session_id)

    def change_password(self, principal: Principal, current: str, replacement: str) -> None:
        """Verify the current password, replace it and revoke all of the user's sessions."""
        with self._storage.transaction() as tx:
            account = self._actor(tx, principal, lock=True)
            valid = self._passwords.verify(account.password_hash, current)
            if valid and current == replacement:
                raise Conflict("New password must differ from the current password")
            now = datetime.now(UTC)
            if valid:
                account.password_hash = self._passwords.hash(replacement)
                tx.revoke_sessions(account.id, now)
            tx.audit("password_changed" if valid else "password_change_failed", now, actor=account.id)
        if not valid:
            raise Unauthenticated("Invalid current password")

    def _create(
        self, tx: Transaction, username: str, password: str, *, role: Role | None = None,
        audience: Audience | None = None, scopes: list[str] | None = None, actor: UUID | None = None,
    ) -> Account:
        kind = PrincipalType.USER if role is not None else PrincipalType.SERVICE
        if username.startswith("svc-") != (kind == PrincipalType.SERVICE):
            raise Conflict("The svc- prefix is reserved for technical identities")
        now = datetime.now(UTC)
        account = Account(uuid4(), username, self._passwords.hash(password), kind, role, audience, scopes, now)
        if not tx.insert_account(account):
            raise Conflict("Username already exists")
        event = "account_created" if kind == PrincipalType.USER else "service_account_provisioned"
        tx.audit(event, now, actor=actor, target=account.id)
        return account

    def bootstrap_admin(self, username: str, password: str) -> Account:
        """Create the initial administrator through a trusted local operator."""
        with self._storage.transaction() as tx:
            tx.lock_role_changes()
            if tx.has_admin():
                raise Conflict("Administrator already initialized")
            return self._create(tx, username, password, role=Role.ADMIN)

    def provision_service(self, username: str, password: str, audience: Audience, scopes: list[str]) -> Account:
        """Create a technical identity bound to one audience and approved permissions."""
        dedicated = INTROSPECTION_CLIENTS.get(audience)
        if (not scopes or not set(scopes) <= SERVICE_SCOPES.get(audience, frozenset())
                or dedicated and username != dedicated
                or not dedicated and username in INTROSPECTION_CLIENTS.values()):
            raise Forbidden("Invalid technical permissions for this audience")
        with self._storage.transaction() as tx:
            return self._create(tx, username, password, audience=audience, scopes=sorted(set(scopes)))

    def create_user(self, principal: Principal, username: str, password: str) -> Account:
        """Create a viewer account through an authorized administrator."""
        with self._storage.transaction() as tx:
            self._actor(tx, principal, "users:manage", lock=True)
            return self._create(tx, username, password, role=Role.VIEWER, actor=principal.subject)

    def list_users(self, principal: Principal, offset: int, limit: int) -> list[Account]:
        """List accounts for an administrator."""
        with self._storage.transaction() as tx:
            self._actor(tx, principal, "users:read")
            return tx.accounts(offset=offset, limit=limit)

    def list_roles(self, principal: Principal) -> dict[Role, list[str]]:
        """Read the RBAC catalog for a role administrator."""
        with self._storage.transaction() as tx:
            self._actor(tx, principal, "roles:manage")
            return tx.roles()

    def set_role(self, principal: Principal, user_id: UUID, role: Role) -> Account:
        """Assign a human role to another account and revoke its existing sessions."""
        with self._storage.transaction() as tx:
            tx.lock_role_changes()
            self._actor(tx, principal, "roles:manage", lock=True)
            if principal.subject == user_id:
                raise Forbidden("Self-assignment of roles is forbidden")
            user = tx.account(user_id, lock=True)
            if user is None or user.kind != PrincipalType.USER:
                raise NotFound("User not found")
            if user.disabled_at is not None:
                raise Conflict("Disabled user cannot change role")
            if user.role != role:
                now = datetime.now(UTC)
                user.role = role
                tx.revoke_sessions(user.id, now)
                tx.audit("role_changed", now, actor=principal.subject, target=user.id)
            return user

    def disable_account(self, principal: Principal, user_id: UUID) -> Account:
        """Disable a human or technical account and revoke all sessions."""
        with self._storage.transaction() as tx:
            tx.lock_role_changes()
            self._actor(tx, principal, "users:manage", lock=True)
            user = tx.account(user_id, lock=principal.subject != user_id)
            if user is None:
                raise NotFound("Account not found")
            if user.disabled_at is None:
                if user.role == Role.ADMIN and tx.active_admins() <= 1:
                    raise Conflict("Cannot disable the last active administrator")
                now = datetime.now(UTC)
                user.disabled_at = now
                tx.revoke_sessions(user.id, now)
                tx.audit("account_disabled", now, actor=principal.subject, target=user.id)
            return user

    def enable_account(self, principal: Principal, user_id: UUID) -> Account:
        """Re-enable a disabled account. Sessions revoked at disablement stay revoked."""
        with self._storage.transaction() as tx:
            tx.lock_role_changes()
            self._actor(tx, principal, "users:manage", lock=True)
            user = tx.account(user_id, lock=True)
            if user is None:
                raise NotFound("Account not found")
            if user.disabled_at is not None:
                now = datetime.now(UTC)
                user.disabled_at = None
                tx.audit("account_enabled", now, actor=principal.subject, target=user.id)
            return user

    def list_audit(self, principal: Principal, before: int | None, limit: int) -> list[AuditEvent]:
        """Read security events in reverse order with cursor pagination."""
        with self._storage.transaction() as tx:
            self._actor(tx, principal, "audit:read")
            return tx.audit_events(before=before, limit=limit)

    # --- API keys of technical identities (DEP.3A) -------------------------------------------------------------

    @staticmethod
    def _key_account(tx: Transaction, account_id: UUID, *, lock: bool) -> Account:
        account = tx.account(account_id, lock=lock)
        if (
            account is None or account.kind != PrincipalType.SERVICE or account.service_audience is None
            or INTROSPECTION_CLIENTS.get(account.service_audience)
        ):
            raise NotFound("Technical identity not found")
        return account

    @staticmethod
    def _api_key_secret() -> tuple[str, str]:
        prefix = "vqk_" + secrets.token_urlsafe(6)
        return f"{prefix}_{secrets.token_urlsafe(32)}", prefix

    def _issue_api_key(
        self, tx: Transaction, actor: Account, account: Account, scopes: list[str], ttl_days: int,
        now: datetime, rotated_from: UUID | None = None,
    ) -> tuple[ApiKey, str]:
        secret, prefix = self._api_key_secret()
        key = ApiKey(
            uuid4(), account.id, prefix, _fingerprint(secret), sorted(set(scopes)), now,
            now + timedelta(days=ttl_days), actor.id, rotated_from=rotated_from,
        )
        tx.insert_api_key(key)
        return key, secret

    def create_api_key(
        self, principal: Principal, account_id: UUID, scopes: list[str], ttl_days: int,
    ) -> tuple[ApiKey, str]:
        """Create a key for a technical identity; the secret is returned once and never stored."""
        with self._storage.transaction() as tx:
            actor = self._actor(tx, principal, "users:manage", lock=True)
            account = self._key_account(tx, account_id, lock=True)
            granted = set(account.service_scopes or [])
            if account.disabled_at is not None:
                raise Conflict("The technical identity is disabled")
            if not scopes or not set(scopes) <= granted:
                raise Forbidden("Scopes exceed the grant of the technical identity")
            now = datetime.now(UTC)
            if tx.active_api_keys(account.id, now) >= API_KEY_MAX_ACTIVE:
                raise Conflict("Too many active keys: revoke or let one expire")
            key, secret = self._issue_api_key(tx, actor, account, scopes, ttl_days, now)
            tx.audit("api_key_created", now, actor=actor.id, target=key.id)
            return key, secret

    def rotate_api_key(
        self, principal: Principal, key_id: UUID, grace_seconds: int, ttl_days: int,
    ) -> tuple[ApiKey, str]:
        """Issue a replacement with the same scopes; the old key stops working after the grace period."""
        with self._storage.transaction() as tx:
            actor = self._actor(tx, principal, "users:manage", lock=True)
            old = tx.api_key(key_id, lock=True)
            if old is None:
                raise NotFound("API key not found")
            now = datetime.now(UTC)
            if old.revoked_at is not None or old.expires_at <= now:
                raise Conflict("The key is no longer active")
            account = self._key_account(tx, old.account_id, lock=True)
            if account.disabled_at is not None:
                raise Conflict("The technical identity is disabled")
            new, secret = self._issue_api_key(tx, actor, account, old.scopes, ttl_days, now, rotated_from=old.id)
            if grace_seconds == 0:
                old.revoked_at = now
            else:
                old.expires_at = min(old.expires_at, now + timedelta(seconds=grace_seconds))
            tx.audit("api_key_rotated", now, actor=actor.id, target=new.id)
            return new, secret

    def revoke_api_key(self, principal: Principal, key_id: UUID) -> None:
        """Revoke a key immediately; repeating the call changes nothing."""
        with self._storage.transaction() as tx:
            actor = self._actor(tx, principal, "users:manage", lock=True)
            key = tx.api_key(key_id, lock=True)
            if key is None:
                raise NotFound("API key not found")
            if key.revoked_at is None:
                key.revoked_at = datetime.now(UTC)
                tx.audit("api_key_revoked", key.revoked_at, actor=actor.id, target=key.id)

    def list_api_keys(
        self, principal: Principal, account_id: UUID | None, offset: int, limit: int,
    ) -> list[ApiKey]:
        """List key metadata (prefix, scopes, dates); no secret exists to return."""
        with self._storage.transaction() as tx:
            self._actor(tx, principal, "users:manage")
            return tx.api_keys(account_id=account_id, offset=offset, limit=limit)

    def api_key_token(self, secret: str, peer: str) -> tuple[str, int]:
        """Exchange a valid API key for a short-lived JWT carrying the key's scopes (never wider than the grant)."""
        outcome: tuple[str, int] | int | None = None
        with self._storage.transaction() as tx:
            now = datetime.now(UTC)
            until = now + timedelta(seconds=self._policy.window)
            peer_bucket = tx.login_bucket(f"keypeer:{_fingerprint(peer)}", now, until)
            retry = _retry_after(peer_bucket, self._policy.peer_limit, datetime.now(UTC))
            if retry:
                raise RateLimited(retry)
            key = tx.api_key_by_fingerprint(_fingerprint(secret), lock=True)
            account = tx.account(key.account_id, lock=True) if key is not None else None
            usable = (
                key is not None and account is not None and key.revoked_at is None and key.expires_at > now
                and account.kind == PrincipalType.SERVICE and account.disabled_at is None
                and account.service_audience is not None and not INTROSPECTION_CLIENTS.get(account.service_audience)
            )
            scopes = sorted(set(key.scopes) & set(account.service_scopes or [])) if usable else []
            if not usable or not scopes:
                peer_bucket.failures += 1
                tx.audit("api_key_rejected", now, target=key.id if key is not None else None)
            else:
                use = tx.login_bucket(f"keyuse:{key.fingerprint}", now, now + timedelta(seconds=API_KEY_USE_WINDOW))
                if use.failures >= API_KEY_USES_PER_WINDOW:
                    outcome = max(1, math.ceil((use.expires_at - now).total_seconds()))
                    tx.audit("api_key_rate_limited", now, target=key.id)
                else:
                    use.failures += 1
                    key.last_used_at = now
                    ttl = min(self._policy.access_ttl, API_KEY_TOKEN_TTL)
                    audience = account.service_audience
                    principal = Principal(account.id, PrincipalType.SERVICE, audience, frozenset(scopes))
                    outcome = (self._tokens.issue(principal, now, ttl), ttl)
                    tx.audit("api_key_token_issued", now, actor=account.id, target=key.id)
        if isinstance(outcome, int):
            raise RateLimited(outcome)
        if outcome is None:
            raise Unauthenticated("Invalid API key")
        return outcome
