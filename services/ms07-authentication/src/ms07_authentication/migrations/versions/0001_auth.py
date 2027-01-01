"""Create the initial authentication schema and seed the RBAC catalog."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001_auth"
down_revision = None
branch_labels = None
depends_on = None

_GRANTS = {
    "admin": (
        "audit:read", "datasets:read", "datasets:write", "diagnostics:create", "diagnostics:read",
        "inspections:create", "inspections:read", "models:publish", "models:read", "models:write",
        "roles:manage", "users:manage", "users:read",
    ),
    "operator": ("inspections:create", "inspections:read", "diagnostics:read"),
    "data_engineer": ("datasets:read", "datasets:write"),
    "ml_engineer": ("datasets:read", "models:read", "models:write"),
    "quality_manager": ("inspections:read", "diagnostics:create", "diagnostics:read", "models:read", "models:publish"),
    "viewer": ("inspections:read",),
}


def upgrade() -> None:
    """Create persistent users, permissions, sessions, attempt windows and audits."""
    roles = op.create_table("roles", sa.Column("name", sa.String(24), primary_key=True))
    permissions = op.create_table("permissions", sa.Column("name", sa.String(48), primary_key=True))
    grants = op.create_table(
        "role_permissions",
        sa.Column("role", sa.String(24), sa.ForeignKey("roles.name"), primary_key=True),
        sa.Column("permission", sa.String(48), sa.ForeignKey("permissions.name"), primary_key=True),
    )
    op.bulk_insert(roles, [{"name": role} for role in _GRANTS])
    op.bulk_insert(permissions, [{"name": name} for name in sorted({p for grants in _GRANTS.values() for p in grants})])
    op.bulk_insert(grants, [{"role": role, "permission": perm} for role, perms in _GRANTS.items() for perm in perms])
    op.create_table(
        "accounts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("username", sa.String(64), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("role", sa.String(24), sa.ForeignKey("roles.name")),
        sa.Column("service_audience", sa.String(32)),
        sa.Column("service_scopes", JSONB(none_as_null=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("disabled_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "(kind = 'user' AND role IS NOT NULL AND service_audience IS NULL AND service_scopes IS NULL)"
            " OR (kind = 'service' AND role IS NULL AND service_audience IS NOT NULL"
            " AND service_scopes IS NOT NULL AND jsonb_typeof(service_scopes) = 'array')",
            name="account_principal_shape",
        ),
    )
    op.create_table(
        "login_sessions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("account_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("audience", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("expires_at > created_at", name="session_expiration_order"),
    )
    op.create_index("ix_login_sessions_account_id", "login_sessions", ["account_id"])
    op.create_index("ix_login_sessions_expires_at", "login_sessions", ["expires_at"])
    op.create_table(
        "refresh_credentials",
        sa.Column("fingerprint", sa.String(64), primary_key=True),
        sa.Column("session_id", sa.Uuid(), sa.ForeignKey("login_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_refresh_credentials_session_id", "refresh_credentials", ["session_id"])
    op.create_table(
        "login_buckets",
        sa.Column("key", sa.String(80), primary_key=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("failures", sa.Integer(), nullable=False),
    )
    op.create_index("ix_login_buckets_expires_at", "login_buckets", ["expires_at"])
    op.create_table(
        "audit_events",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event", sa.String(48), nullable=False),
        sa.Column("actor_id", sa.Uuid()),
        sa.Column("target_id", sa.Uuid()),
        sa.Column("session_id", sa.Uuid()),
    )


def downgrade() -> None:
    """Drop the initial schema in dependency order."""
    for name in ("audit_events", "login_buckets", "refresh_credentials", "login_sessions", "accounts",
                 "role_permissions", "permissions", "roles"):
        op.drop_table(name)
