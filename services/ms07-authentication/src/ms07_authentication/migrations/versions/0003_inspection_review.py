"""Grant inspection review and export to designated human roles."""

from alembic import op

revision = "0003_inspection_review"
down_revision = "0002_model_deploy"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("INSERT INTO permissions(name) VALUES ('inspections:review'), ('inspections:export')")
    op.execute("""
        INSERT INTO role_permissions(role, permission)
        SELECT role, permission FROM (VALUES ('admin'), ('quality_manager')) AS roles(role)
        CROSS JOIN (VALUES ('inspections:review'), ('inspections:export')) AS grants(permission)
    """)


def downgrade() -> None:
    op.execute("DELETE FROM role_permissions WHERE permission IN ('inspections:review','inspections:export')")
    op.execute("DELETE FROM permissions WHERE name IN ('inspections:review','inspections:export')")
