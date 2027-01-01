"""Create the MS03 publication catalogue."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_catalogue"
down_revision = None


def upgrade() -> None:
    """Create the version, publication, object and operation tables."""
    op.create_table(
        "categories",
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.PrimaryKeyConstraint("name", name=op.f("pk_categories")),
    )
    op.create_table(
        "objects",
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name=op.f("ck_objects_sha256")),
        sa.CheckConstraint("size_bytes >= 0", name=op.f("ck_objects_positive_size")),
        sa.PrimaryKeyConstraint("sha256", name=op.f("pk_objects")),
    )
    op.create_table(
        "datasets",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("category", sa.String(length=128), nullable=False),
        sa.Column("license", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["category"], ["categories.name"], name=op.f("fk_datasets_category_categories")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_datasets")),
    )
    op.create_table(
        "dataset_versions",
        sa.Column("dataset_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.String(length=64), nullable=False),
        sa.Column("parent_version", sa.String(length=64), nullable=True),
        sa.Column("provenance", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint("version ~ '^[0-9a-f]{64}$'", name=op.f("ck_dataset_versions_sha256")),
        sa.CheckConstraint("parent_version IS NULL OR parent_version <> version", name=op.f("ck_dataset_versions_distinct_parent")),
        sa.ForeignKeyConstraint(
            ["dataset_id", "parent_version"],
            ["dataset_versions.dataset_id", "dataset_versions.version"],
            name=op.f("fk_dataset_versions_dataset_id_dataset_versions"),
        ),
        sa.ForeignKeyConstraint(["dataset_id"], ["datasets.id"], name=op.f("fk_dataset_versions_dataset_id_datasets")),
        sa.PrimaryKeyConstraint("dataset_id", "version", name=op.f("pk_dataset_versions")),
    )
    op.create_table(
        "operations",
        sa.Column("id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("dataset_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=12), nullable=False),
        sa.Column("attempts", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("state IN ('transferring', 'failed', 'ready')", name=op.f("ck_operations_state")),
        sa.CheckConstraint("attempts > 0", name=op.f("ck_operations_positive_attempts")),
        sa.ForeignKeyConstraint(
            ["dataset_id", "version"],
            ["dataset_versions.dataset_id", "dataset_versions.version"],
            name=op.f("fk_operations_dataset_id_dataset_versions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operations")),
        sa.UniqueConstraint("dataset_id", "version", name=op.f("uq_operations_dataset_id")),
    )
    op.create_table(
        "publications",
        sa.Column("dataset_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.String(length=64), nullable=False),
        sa.Column("layer", sa.String(length=8), nullable=False),
        sa.Column("quality", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("ready_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("layer IN ('bronze', 'silver', 'gold')", name=op.f("ck_publications_layer")),
        sa.ForeignKeyConstraint(
            ["dataset_id", "version"],
            ["dataset_versions.dataset_id", "dataset_versions.version"],
            name=op.f("fk_publications_dataset_id_dataset_versions"),
        ),
        sa.PrimaryKeyConstraint("dataset_id", "version", "layer", name=op.f("pk_publications")),
    )
    op.create_table(
        "object_references",
        sa.Column("dataset_id", sa.String(length=64), nullable=False),
        sa.Column("version", sa.String(length=64), nullable=False),
        sa.Column("layer", sa.String(length=8), nullable=False),
        sa.Column("relative_path", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.CheckConstraint(
            "kind IN ('image', 'mask', 'license', 'readme', 'other', 'artifact')", name=op.f("ck_object_references_kind")
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "version", "layer"],
            ["publications.dataset_id", "publications.version", "publications.layer"],
            name=op.f("fk_object_references_dataset_id_publications"),
        ),
        sa.ForeignKeyConstraint(["sha256"], ["objects.sha256"], name=op.f("fk_object_references_sha256_objects")),
        sa.PrimaryKeyConstraint("dataset_id", "version", "layer", "relative_path", name=op.f("pk_object_references")),
    )
    op.create_index("ix_object_references_sha256", "object_references", ["sha256"], unique=False)
    op.create_table(
        "operation_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("operation_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("event", sa.String(length=32), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["operation_id"], ["operations.id"], name=op.f("fk_operation_events_operation_id_operations")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operation_events")),
    )
    op.create_index("ix_operation_events_operation_id", "operation_events", ["operation_id", "id"], unique=False)


def downgrade() -> None:
    """Drop the initial tables in dependency order."""
    op.drop_table("operation_events")
    op.drop_table("object_references")
    op.drop_table("publications")
    op.drop_table("operations")
    op.drop_table("dataset_versions")
    op.drop_table("datasets")
    op.drop_table("objects")
    op.drop_table("categories")
