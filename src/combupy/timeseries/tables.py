"""The time-series tables, as SQLAlchemy metadata: the tables of tickers and series, and the shape
of a data table.

`TimeseriesTables(schema, registry_tables)` builds the ticker and series tables in
TIMESERIES_SCHEMA, as the time-series chain's migration creates them
(`schema/environment/timeseries/`). They have metadata of their own, never the registry's:
autogenerate compares the registry's metadata with the database, and these tables belong to
another chain. The foreign keys to `entity_type` and `entity` name the registry's tables, in the
registry schema.

`data_table(schema, storage)` builds the data table a ticker's `Storage` names: `series_id`,
`ref_ts`, `issue_ts` on a double axis, and `value` of the ticker's value type, with the primary key
`(series_id, ref_ts[, issue_ts])`. Data tables are created at runtime, outside every migration
chain (`combupy.timeseries.data_tables`).

`series_id` has no foreign key to `series`. The point writer registers a series in the
transaction that writes its first points, and whatever deletes a series deletes its points from
its ticker's data table too, in one transaction. A foreign key would check every new point
instead, which made loading two million new points into a hypertable 60% slower.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from functools import partial
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from combupy.schema.tables import BIGINT, NAMING_CONVENTION, RegistryTables
from combupy.timeseries.definitions import Storage, ValueType


def named_entity(entity: sa.FromClause, values: Iterable[int | str]) -> sa.ColumnElement[bool]:
    """Whether a row of `entity`, the registry's entity table or an alias of it, is an entity
    that `values` names, by its id (an integer) or its key (a string). An id beyond `BIGINT`
    names none."""
    values = list(values)
    ids = [value for value in values if isinstance(value, int) and value in BIGINT]
    keys = [value for value in values if isinstance(value, str)]
    return sa.or_(entity.c.id.in_(ids), entity.c.key.in_(keys))


VALUE_COLUMN_TYPES: dict[ValueType, Callable[[], sa.types.TypeEngine[Any]]] = {
    "float": sa.Double,
    "int": sa.BigInteger,
    "numeric": sa.Numeric,
    "bool": sa.Boolean,
    "text": sa.Text,
}
"""The column type of a data table's `value`, by the value type of its tickers."""

TIMESTAMP = partial(sa.DateTime, timezone=True)


class TimeseriesTables:
    """The tables of tickers and series in one schema."""

    def __init__(self, schema: str, registry_tables: RegistryTables) -> None:
        self.schema = schema
        self.metadata = metadata = sa.MetaData(schema=schema, naming_convention=NAMING_CONVENTION)

        self.ticker = sa.Table(
            "ticker",
            metadata,
            sa.Column("id", sa.Integer, sa.Identity(), primary_key=True),
            sa.Column("code", sa.Text, nullable=False, unique=True),
            sa.Column("name", sa.Text, nullable=False),
            sa.Column("description", sa.Text, nullable=False, server_default=""),
            sa.Column("unit", sa.Text, nullable=False, server_default=""),
            sa.Column("value_type", sa.Text, nullable=False),
            sa.Column("time_axis_mode", sa.Text, nullable=False),
            sa.Column("data_table", sa.Text, nullable=False),
        )
        self.ticker_dimension = sa.Table(
            "ticker_dimension",
            metadata,
            sa.Column(
                "ticker_id",
                sa.Integer,
                sa.ForeignKey(self.ticker.c.id, ondelete="CASCADE"),
                primary_key=True,
            ),
            sa.Column("position", sa.SmallInteger, primary_key=True),
            sa.Column("name", sa.Text, nullable=False),
            sa.Column("kind", sa.Text, nullable=False),
            sa.Column(
                "entity_type_id", sa.Integer, sa.ForeignKey(registry_tables.entity_type.c.id)
            ),
            sa.UniqueConstraint("ticker_id", "name"),
        )
        self.series = sa.Table(
            "series",
            metadata,
            sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
            sa.Column("ticker_id", sa.Integer, sa.ForeignKey(self.ticker.c.id), nullable=False),
            sa.Column("dimension_values", postgresql.ARRAY(sa.Text), nullable=False),
            sa.UniqueConstraint("ticker_id", "dimension_values"),
        )
        self.series_entity = sa.Table(
            "series_entity",
            metadata,
            sa.Column(
                "series_id",
                sa.BigInteger,
                sa.ForeignKey(self.series.c.id, ondelete="CASCADE"),
                primary_key=True,
            ),
            sa.Column("position", sa.SmallInteger, primary_key=True),
            sa.Column(
                "entity_id",
                sa.BigInteger,
                sa.ForeignKey(registry_tables.entity.c.id),
                nullable=False,
                index=True,
            ),
        )

    def ticker_id(self, code: str) -> sa.ScalarSelect[int]:
        """The id of the ticker `code`, as a subquery."""
        return sa.select(self.ticker.c.id).where(self.ticker.c.code == code).scalar_subquery()


def data_table(schema: str, storage: Storage) -> sa.Table:
    """The data table that `storage` names, in `schema`, for its kind of point.

    Each call builds it in metadata of its own, so that a data table that was never created
    leaves nothing behind.
    """
    metadata = sa.MetaData(schema=schema, naming_convention=NAMING_CONVENTION)
    issue_ts = [sa.Column("issue_ts", TIMESTAMP(), primary_key=True)]
    kind = storage.kind
    return sa.Table(
        storage.data_table,
        metadata,
        sa.Column("series_id", sa.BigInteger, primary_key=True),
        sa.Column("ref_ts", TIMESTAMP(), primary_key=True),
        *(issue_ts if kind.time_axis_mode == "double" else []),
        sa.Column("value", VALUE_COLUMN_TYPES[kind.value_type]()),
    )
