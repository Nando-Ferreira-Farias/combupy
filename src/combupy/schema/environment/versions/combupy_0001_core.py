"""the registry's core tables

Revision ID: combupy_0001
Revises:
Create Date: 2026-12-12 19:17:45.356600

The first revision of combupy's core chain: datasets, entity types, entities and their claims,
hierarchies with their rules and edges, and aliases.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "combupy_0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("combupy",)
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "dataset",
        sa.Column("id", sa.SmallInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("priority", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("timezone", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.CheckConstraint(
            "kind IN ('curated', 'source', 'derived')", name=op.f("ck_dataset_kind")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dataset")),
        sa.UniqueConstraint("key", name=op.f("uq_dataset_key")),
    )
    op.create_table(
        "entity_type",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("parent_id", sa.Integer(), nullable=True),
        sa.Column("is_abstract", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.ForeignKeyConstraint(
            ["parent_id"], ["entity_type.id"], name=op.f("fk_entity_type_parent_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_entity_type")),
        sa.UniqueConstraint("code", name=op.f("uq_entity_type_code")),
    )
    op.create_table(
        "hierarchy",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hierarchy")),
        sa.UniqueConstraint("code", name=op.f("uq_hierarchy_code")),
    )
    op.create_table(
        "entity",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("type_id", sa.Integer(), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("lifetime", postgresql.TSTZRANGE(), nullable=False),
        sa.CheckConstraint("NOT isempty(lifetime)", name=op.f("ck_entity_lifetime_not_empty")),
        sa.ForeignKeyConstraint(["type_id"], ["entity_type.id"], name=op.f("fk_entity_type_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_entity")),
        sa.UniqueConstraint("key", name=op.f("uq_entity_key")),
    )
    op.create_table(
        "hierarchy_rule",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("hierarchy_id", sa.Integer(), nullable=False),
        sa.Column("parent_type_id", sa.Integer(), nullable=True),
        sa.Column("child_type_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["child_type_id"], ["entity_type.id"], name=op.f("fk_hierarchy_rule_child_type_id")
        ),
        sa.ForeignKeyConstraint(
            ["hierarchy_id"], ["hierarchy.id"], name=op.f("fk_hierarchy_rule_hierarchy_id")
        ),
        sa.ForeignKeyConstraint(
            ["parent_type_id"], ["entity_type.id"], name=op.f("fk_hierarchy_rule_parent_type_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hierarchy_rule")),
        sa.UniqueConstraint(
            "hierarchy_id",
            "parent_type_id",
            "child_type_id",
            name=op.f("uq_hierarchy_rule_hierarchy_id_parent_type_id_child_type_id"),
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_table(
        "entity_alias",
        sa.Column("scheme", sa.Text(), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("valid", postgresql.TSTZRANGE(), nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("dataset_id", sa.SmallInteger(), nullable=False),
        postgresql.ExcludeConstraint(
            (sa.column("scheme"), "="),
            (sa.column("code"), "="),
            (sa.column("valid"), "&&"),
            using="gist",
            name="ex_entity_alias",
        ),
        sa.CheckConstraint("NOT isempty(valid)", name=op.f("ck_entity_alias_valid_not_empty")),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["dataset.id"], name=op.f("fk_entity_alias_dataset_id")
        ),
        sa.ForeignKeyConstraint(
            ["entity_id"], ["entity.id"], name=op.f("fk_entity_alias_entity_id")
        ),
    )
    op.create_table(
        "entity_claim",
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("dataset_id", sa.SmallInteger(), nullable=False),
        sa.Column("type_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("lifetime", postgresql.TSTZRANGE(), nullable=False),
        sa.CheckConstraint(
            "NOT isempty(lifetime)", name=op.f("ck_entity_claim_lifetime_not_empty")
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["dataset.id"], name=op.f("fk_entity_claim_dataset_id")
        ),
        sa.ForeignKeyConstraint(
            ["entity_id"], ["entity.id"], name=op.f("fk_entity_claim_entity_id")
        ),
        sa.ForeignKeyConstraint(
            ["type_id"], ["entity_type.id"], name=op.f("fk_entity_claim_type_id")
        ),
        sa.PrimaryKeyConstraint("entity_id", "dataset_id", name=op.f("pk_entity_claim")),
    )
    op.create_table(
        "hierarchy_edge",
        sa.Column("hierarchy_id", sa.Integer(), nullable=False),
        sa.Column("child_id", sa.BigInteger(), nullable=False),
        sa.Column("parent_id", sa.BigInteger(), nullable=True),
        sa.Column("dataset_id", sa.SmallInteger(), nullable=False),
        sa.Column("valid", postgresql.TSTZRANGE(), nullable=False),
        postgresql.ExcludeConstraint(
            (sa.column("hierarchy_id"), "="),
            (sa.column("child_id"), "="),
            (sa.column("dataset_id"), "="),
            (sa.column("valid"), "&&"),
            using="gist",
            name="ex_hierarchy_edge",
        ),
        sa.CheckConstraint("NOT isempty(valid)", name=op.f("ck_hierarchy_edge_valid_not_empty")),
        sa.CheckConstraint("parent_id <> child_id", name=op.f("ck_hierarchy_edge_not_own_parent")),
        sa.ForeignKeyConstraint(
            ["child_id"], ["entity.id"], name=op.f("fk_hierarchy_edge_child_id")
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["dataset.id"], name=op.f("fk_hierarchy_edge_dataset_id")
        ),
        sa.ForeignKeyConstraint(
            ["hierarchy_id"], ["hierarchy.id"], name=op.f("fk_hierarchy_edge_hierarchy_id")
        ),
        sa.ForeignKeyConstraint(
            ["parent_id"], ["entity.id"], name=op.f("fk_hierarchy_edge_parent_id")
        ),
    )


def downgrade() -> None:
    op.drop_table("hierarchy_edge")
    op.drop_table("entity_claim")
    op.drop_table("entity_alias")
    op.drop_table("hierarchy_rule")
    op.drop_table("entity")
    op.drop_table("hierarchy")
    op.drop_table("entity_type")
    op.drop_table("dataset")
