"""Grant quality intelligence reading and alert management to designated roles."""

from alembic import op

revision = "0004_quality_intelligence"
down_revision = "0003_inspection_review"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("INSERT INTO permissions(name) VALUES ('quality:read'), ('quality:manage')")
    op.execute("""
        INSERT INTO role_permissions(role, permission) VALUES
            ('admin', 'quality:read'), ('quality_manager', 'quality:read'), ('ml_engineer', 'quality:read'),
            ('admin', 'quality:manage'), ('quality_manager', 'quality:manage')
    """)


def downgrade() -> None:
    op.execute("DELETE FROM role_permissions WHERE permission IN ('quality:read','quality:manage')")
    op.execute("DELETE FROM permissions WHERE name IN ('quality:read','quality:manage')")
