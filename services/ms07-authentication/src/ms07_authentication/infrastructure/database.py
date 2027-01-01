"""PostgreSQL storage and SQLAlchemy mappings."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from uuid import UUID

from alembic.config import Config
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Uuid,
    create_engine,
    func,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session, registry, sessionmaker

from ms07_authentication.domain.models import (
    Account,
    ApiKey,
    Audience,
    AuditEvent,
    LoginBucket,
    LoginSession,
    PrincipalType,
    RefreshCredential,
    Role,
)

metadata = MetaData()
_registry = registry(metadata=metadata)


def _enum(enum: type[Role] | type[Audience] | type[PrincipalType], length: int) -> Enum:
    return Enum(enum, values_callable=lambda cls: [value.value for value in cls], native_enum=False, length=length)


roles = Table("roles", metadata, Column("name", _enum(Role, 24), primary_key=True))
permissions = Table("permissions", metadata, Column("name", String(48), primary_key=True))
role_permissions = Table(
    "role_permissions",
    metadata,
    Column("role", _enum(Role, 24), ForeignKey("roles.name"), primary_key=True),
    Column("permission", String(48), ForeignKey("permissions.name"), primary_key=True),
)
accounts = Table(
    "accounts",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("username", String(64), nullable=False, unique=True),
    Column("password_hash", String(255), nullable=False),
    Column("kind", _enum(PrincipalType, 8), nullable=False),
    Column("role", _enum(Role, 24), ForeignKey("roles.name")),
    Column("service_audience", _enum(Audience, 32)),
    Column("service_scopes", JSONB(none_as_null=True)),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("disabled_at", DateTime(timezone=True)),
    CheckConstraint(
        "(kind = 'user' AND role IS NOT NULL AND service_audience IS NULL AND service_scopes IS NULL)"
        " OR (kind = 'service' AND role IS NULL AND service_audience IS NOT NULL"
        " AND service_scopes IS NOT NULL AND jsonb_typeof(service_scopes) = 'array')",
        name="account_principal_shape",
    ),
)
sessions = Table(
    "login_sessions",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("account_id", Uuid, ForeignKey("accounts.id"), nullable=False, index=True),
    Column("audience", _enum(Audience, 32), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False, index=True),
    Column("revoked_at", DateTime(timezone=True)),
    CheckConstraint("expires_at > created_at", name="session_expiration_order"),
)
refresh_credentials = Table(
    "refresh_credentials",
    metadata,
    Column("fingerprint", String(64), primary_key=True),
    Column("session_id", Uuid, ForeignKey("login_sessions.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("consumed_at", DateTime(timezone=True)),
)
login_buckets = Table(
    "login_buckets",
    metadata,
    Column("key", String(80), primary_key=True),
    Column("expires_at", DateTime(timezone=True), nullable=False, index=True),
    Column("failures", Integer, nullable=False),
)
audit_events = Table(
    "audit_events",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("event", String(48), nullable=False),
    Column("actor_id", Uuid),
    Column("target_id", Uuid),
    Column("session_id", Uuid),
)
api_keys = Table(
    "api_keys",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("account_id", Uuid, ForeignKey("accounts.id"), nullable=False, index=True),
    Column("prefix", String(16), nullable=False),
    Column("fingerprint", String(64), nullable=False, unique=True),
    Column("scopes", JSONB(none_as_null=True), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("created_by", Uuid, nullable=False),
    Column("revoked_at", DateTime(timezone=True)),
    Column("rotated_from", Uuid),
    Column("last_used_at", DateTime(timezone=True)),
    CheckConstraint("expires_at > created_at", name="api_key_expiration_order"),
    CheckConstraint("jsonb_typeof(scopes) = 'array'", name="api_key_scopes_array"),
)
_registry.map_imperatively(Account, accounts)
_registry.map_imperatively(ApiKey, api_keys)
_registry.map_imperatively(LoginSession, sessions)
_registry.map_imperatively(RefreshCredential, refresh_credentials)
_registry.map_imperatively(LoginBucket, login_buckets)
_registry.map_imperatively(AuditEvent, audit_events)


def migration_config() -> Config:
    """Locate the migration scripts inside the installed package."""
    config = Config()
    config.set_main_option("script_location", "ms07_authentication:migrations")
    return config


class Database:
    """Manage PostgreSQL connections and request transactions."""

    def __init__(self, url: URL) -> None:
        self.engine = create_engine(
            url, hide_parameters=True, pool_pre_ping=True, pool_size=5, max_overflow=3, pool_timeout=5,
            connect_args={"connect_timeout": 3, "application_name": "vq360-ms07"},
        )
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)

    @contextmanager
    def transaction(self) -> Iterator["PostgresTransaction"]:
        """Commit on normal exit or roll back on failure."""
        with self._sessions.begin() as db:
            yield PostgresTransaction(db)

    def ready(self, revision: str) -> bool:
        """Check that the connected database is at the expected migration."""
        with self.engine.connect() as connection:
            versions = connection.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
            return versions == [revision]


class PostgresTransaction:
    """Implement the authentication data port with PostgreSQL locking."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def lock_role_changes(self) -> None:
        """Serialize changes that can affect the active administrator count."""
        self._db.execute(select(func.pg_advisory_xact_lock(360, 7)))

    def account(self, account_id: UUID, *, lock: bool = False) -> Account | None:
        return self._db.get(Account, account_id, with_for_update=True if lock else None, populate_existing=lock)

    def account_by_name(self, username: str, *, lock: bool = False) -> Account | None:
        query = select(Account).where(accounts.c.username == username)
        return self._db.scalar(query.with_for_update() if lock else query)

    def insert_account(self, account: Account) -> bool:
        values = {column.name: getattr(account, column.name) for column in accounts.columns}
        query = insert(accounts).values(**values).on_conflict_do_nothing(index_elements=["username"])
        return self._db.scalar(query.returning(accounts.c.id)) is not None

    def accounts(self, *, offset: int, limit: int) -> list[Account]:
        return list(self._db.scalars(select(Account).order_by(accounts.c.id).offset(offset).limit(limit)))

    def active_admins(self) -> int:
        query = select(func.count()).select_from(accounts).where(
            accounts.c.role == Role.ADMIN, accounts.c.disabled_at.is_(None),
        )
        return self._db.execute(query).scalar_one()

    def has_admin(self) -> bool:
        query = select(accounts.c.id).where(accounts.c.role == Role.ADMIN).limit(1)
        return self._db.scalar(query) is not None

    def permissions(self, role: Role) -> list[str]:
        query = select(role_permissions.c.permission).where(role_permissions.c.role == role)
        return list(self._db.scalars(query.order_by(role_permissions.c.permission)))

    def roles(self) -> dict[Role, list[str]]:
        result: dict[Role, list[str]] = {role: [] for role in self._db.scalars(select(roles.c.name))}
        for role, permission in self._db.execute(select(role_permissions).order_by(*role_permissions.c)):
            result[role].append(permission)
        return result

    def session(self, session_id: UUID) -> LoginSession | None:
        return self._db.get(LoginSession, session_id, populate_existing=True)

    def insert_session(self, session: LoginSession) -> None:
        self._db.add(session)
        self._db.flush()

    def sessions(self, account_id: UUID, *, offset: int, limit: int) -> list[LoginSession]:
        query = select(LoginSession).where(sessions.c.account_id == account_id)
        query = query.order_by(sessions.c.created_at.desc(), sessions.c.id).offset(offset).limit(limit)
        return list(self._db.scalars(query))

    def revoke_sessions(self, account_id: UUID, now: datetime) -> None:
        query = update(sessions).where(sessions.c.account_id == account_id, sessions.c.revoked_at.is_(None))
        self._db.execute(query.values(revoked_at=now))

    def refresh(self, fingerprint: str) -> RefreshCredential | None:
        return self._db.get(RefreshCredential, fingerprint, populate_existing=True)

    def insert_refresh(self, credential: RefreshCredential) -> None:
        self._db.add(credential)

    def login_bucket(self, key: str, now: datetime, expires_at: datetime) -> LoginBucket:
        self._db.execute(
            insert(login_buckets).values(key=key, failures=0, expires_at=expires_at).on_conflict_do_nothing(),
        )
        bucket = self._db.execute(
            select(LoginBucket).where(login_buckets.c.key == key).with_for_update(),
        ).scalar_one()
        if bucket.expires_at <= now:
            bucket.failures = 0
            bucket.expires_at = expires_at
        return bucket

    def insert_api_key(self, key: ApiKey) -> None:
        self._db.add(key)
        self._db.flush()

    def api_key(self, key_id: UUID, *, lock: bool = False) -> ApiKey | None:
        return self._db.get(ApiKey, key_id, with_for_update=True if lock else None, populate_existing=lock)

    def api_key_by_fingerprint(self, fingerprint: str, *, lock: bool = False) -> ApiKey | None:
        query = select(ApiKey).where(api_keys.c.fingerprint == fingerprint)
        return self._db.scalar(query.with_for_update() if lock else query)

    def api_keys(self, *, account_id: UUID | None, offset: int, limit: int) -> list[ApiKey]:
        query = select(ApiKey)
        if account_id is not None:
            query = query.where(api_keys.c.account_id == account_id)
        query = query.order_by(api_keys.c.created_at.desc(), api_keys.c.id).offset(offset).limit(limit)
        return list(self._db.scalars(query))

    def active_api_keys(self, account_id: UUID, now: datetime) -> int:
        query = select(func.count()).select_from(api_keys).where(
            api_keys.c.account_id == account_id, api_keys.c.revoked_at.is_(None), api_keys.c.expires_at > now,
        )
        return self._db.execute(query).scalar_one()

    def audit(
        self, event: str, at: datetime, *, actor: UUID | None = None,
        target: UUID | None = None, session_id: UUID | None = None,
    ) -> None:
        self._db.execute(
            audit_events.insert().values(event=event, at=at, actor_id=actor, target_id=target, session_id=session_id),
        )

    def audit_events(self, *, before: int | None, limit: int) -> list[AuditEvent]:
        query = select(AuditEvent).order_by(audit_events.c.id.desc()).limit(limit)
        if before is not None:
            query = query.where(audit_events.c.id < before)
        return list(self._db.scalars(query))
