"""Relational catalogue for content-addressed dataset publications."""

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData(naming_convention={
    "pk": "pk_%(table_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
})

categories = Table("categories", metadata, Column("name", String(128), primary_key=True))
datasets = Table(
    "datasets", metadata,
    Column("id", String(64), primary_key=True),
    Column("name", String(128), nullable=False),
    Column("category", ForeignKey("categories.name"), nullable=False),
    Column("license", Text, nullable=False),
)
versions = Table(
    "dataset_versions", metadata,
    Column("dataset_id", ForeignKey("datasets.id"), primary_key=True),
    Column("version", String(64), primary_key=True),
    Column("parent_version", String(64)),
    Column("provenance", JSONB, nullable=False),
    ForeignKeyConstraint(["dataset_id", "parent_version"], ["dataset_versions.dataset_id", "dataset_versions.version"]),
    CheckConstraint("version ~ '^[0-9a-f]{64}$'", name="sha256"),
    CheckConstraint("parent_version IS NULL OR parent_version <> version", name="distinct_parent"),
)
publications = Table(
    "publications", metadata,
    Column("dataset_id", String(64), primary_key=True),
    Column("version", String(64), primary_key=True),
    Column("layer", String(8), primary_key=True),
    Column("quality", JSONB, nullable=False),
    Column("ready_at", DateTime(timezone=True)),
    ForeignKeyConstraint(["dataset_id", "version"], ["dataset_versions.dataset_id", "dataset_versions.version"]),
    CheckConstraint("layer IN ('bronze', 'silver', 'gold')", name="layer"),
)
objects = Table(
    "objects", metadata,
    Column("sha256", String(64), primary_key=True),
    Column("size_bytes", BigInteger, nullable=False),
    CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256"),
    CheckConstraint("size_bytes >= 0", name="positive_size"),
)
references = Table(
    "object_references", metadata,
    Column("dataset_id", String(64), primary_key=True),
    Column("version", String(64), primary_key=True),
    Column("layer", String(8), primary_key=True),
    Column("relative_path", Text, primary_key=True),
    Column("sha256", ForeignKey("objects.sha256"), nullable=False),
    Column("kind", String(16), nullable=False),
    ForeignKeyConstraint(["dataset_id", "version", "layer"],
                         ["publications.dataset_id", "publications.version", "publications.layer"]),
    CheckConstraint("kind IN ('image', 'mask', 'license', 'readme', 'other', 'artifact')", name="kind"),
    Index("ix_object_references_sha256", "sha256"),
)
operations = Table(
    "operations", metadata,
    Column("id", Uuid(as_uuid=False), primary_key=True),
    Column("dataset_id", String(64), nullable=False),
    Column("version", String(64), nullable=False),
    Column("state", String(12), nullable=False),
    Column("attempts", BigInteger, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    ForeignKeyConstraint(["dataset_id", "version"], ["dataset_versions.dataset_id", "dataset_versions.version"]),
    UniqueConstraint("dataset_id", "version"),
    CheckConstraint("state IN ('transferring', 'failed', 'ready')", name="state"),
    CheckConstraint("attempts > 0", name="positive_attempts"),
)
events = Table(
    "operation_events", metadata,
    Column("id", BigInteger, Identity(), primary_key=True),
    Column("operation_id", ForeignKey("operations.id"), nullable=False),
    Column("event", String(32), nullable=False),
    Column("at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Index("ix_operation_events_operation_id", "operation_id", "id"),
)
