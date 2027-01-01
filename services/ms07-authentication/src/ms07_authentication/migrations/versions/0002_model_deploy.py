"""Grant the new deployment permission to existing administrators."""

from alembic import op

revision = "0002_model_deploy"
down_revision = "0001_auth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("INSERT INTO permissions (name) VALUES ('models:deploy')")
    op.execute("INSERT INTO role_permissions (role, permission) VALUES ('admin', 'models:deploy')")


def downgrade() -> None:
    op.execute("DELETE FROM role_permissions WHERE permission = 'models:deploy'")
    op.execute("DELETE FROM permissions WHERE name = 'models:deploy'")
