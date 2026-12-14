"""the ticker and series tables

Revision ID: timeseries_0001
Revises:
Create Date: 2026-12-13 10:00:00.000000

The first revision of combupy's time-series chain: tickers, their dimensions, and their series.
It runs in TIMESERIES_SCHEMA, with the registry schema next on the search path, so that
`entity` and `entity_type` name the registry's tables.

A series' dimension values are text, one per dimension in the dimensions' order, an entity
dimension's value being the entity's id. They identify the series within its ticker. Each entity
dimension's value is also a row of `series_entity`, whose foreign key keeps the entity from being
deleted while a series uses it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "timeseries_0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("timeseries",)
# It needs the core chain's `entity` and `entity_type`, but can't name the core chain here: it
# keeps a version table of its own, in TIMESERIES_SCHEMA. `migrate` applies it after the core
# chain instead.
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ticker",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("unit", sa.Text(), server_default="", nullable=False),
        sa.Column("value_type", sa.Text(), nullable=False),
        sa.Column("time_axis_mode", sa.Text(), nullable=False),
        sa.Column("data_table", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "value_type IN ('float', 'int', 'numeric', 'bool', 'text')",
            name=op.f("ck_ticker_value_type"),
        ),
        sa.CheckConstraint(
            "time_axis_mode IN ('single', 'double')", name=op.f("ck_ticker_time_axis_mode")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ticker")),
        sa.UniqueConstraint("code", name=op.f("uq_ticker_code")),
    )
    op.create_table(
        "ticker_dimension",
        sa.Column("ticker_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("entity_type_id", sa.Integer(), nullable=True),
        sa.CheckConstraint("position >= 1", name=op.f("ck_ticker_dimension_position")),
        sa.CheckConstraint("kind IN ('entity', 'value')", name=op.f("ck_ticker_dimension_kind")),
        sa.CheckConstraint(
            "(kind = 'entity') = (entity_type_id IS NOT NULL)",
            name=op.f("ck_ticker_dimension_entity_type"),
        ),
        sa.ForeignKeyConstraint(
            ["ticker_id"],
            ["ticker.id"],
            name=op.f("fk_ticker_dimension_ticker_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["entity_type_id"],
            ["entity_type.id"],
            name=op.f("fk_ticker_dimension_entity_type_id"),
        ),
        sa.PrimaryKeyConstraint("ticker_id", "position", name=op.f("pk_ticker_dimension")),
        sa.UniqueConstraint("ticker_id", "name", name=op.f("uq_ticker_dimension_ticker_id_name")),
    )
    op.create_table(
        "series",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("ticker_id", sa.Integer(), nullable=False),
        sa.Column("dimension_values", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.CheckConstraint(
            "array_position(dimension_values, NULL) IS NULL",
            name=op.f("ck_series_dimension_values_not_null"),
        ),
        sa.ForeignKeyConstraint(["ticker_id"], ["ticker.id"], name=op.f("fk_series_ticker_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_series")),
        sa.UniqueConstraint(
            "ticker_id", "dimension_values", name=op.f("uq_series_ticker_id_dimension_values")
        ),
    )
    op.create_table(
        "series_entity",
        sa.Column("series_id", sa.BigInteger(), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["series_id"],
            ["series.id"],
            name=op.f("fk_series_entity_series_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["entity_id"], ["entity.id"], name=op.f("fk_series_entity_entity_id")
        ),
        sa.PrimaryKeyConstraint("series_id", "position", name=op.f("pk_series_entity")),
    )
    op.create_index(op.f("ix_series_entity_entity_id"), "series_entity", ["entity_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_series_entity_entity_id"), table_name="series_entity")
    op.drop_table("series_entity")
    op.drop_table("series")
    op.drop_table("ticker_dimension")
    op.drop_table("ticker")
