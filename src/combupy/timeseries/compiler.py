"""The query compiler: a query, checked against its ticker's definition, as one SQL statement.

`compile_query(query, ticker, registry, time_zone)` gives a `Compiled`: the statement, and the
names of the columns it returns. `Compiler.compiled` applies the query in the order the spec
evaluates it, a method per stage:

1. `points`: the ticker's series, one column per dimension, joined to their points in the
   ticker's data table;
2. `range`: the `ref_ts` range;
3. `issue_mode`: on a double axis, which issue of each point is read;
4. `under`: the entities under a hierarchy node that entity dimensions select;
5. `dimension_operations`: each dimension's operation (filter);
6. `resample`: buckets of `ref_ts`;
7. `output`: the long format, ordered by the dimensions' columns, then `ref_ts`.

Each stage takes a `Frame` and returns one. A frame is points in the making: where they come
from, the conditions they meet so far, and their columns. Stages that only select points add
conditions to the frame. A stage that groups points makes a statement of the frame it gets
(`Frame.select`, grouped), and returns a frame over that statement as a subquery, whose columns
the stages after it work on.

An entity dimension's column holds the entity's key. Filters on it match its id or its key.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa

from combupy.periods import instant
from combupy.registry import Registry
from combupy.timeseries.definitions import EntityDimension, Ticker
from combupy.timeseries.query_model import Filter, Query
from combupy.timeseries.tables import data_table

type Column = sa.ColumnElement[Any]


@dataclass(frozen=True)
class Compiled:
    """A compiled query: its statement, and the names of the columns that it returns."""

    statement: sa.Select[Any]
    names: tuple[str, ...]


def compile_query(query: Query, ticker: Ticker, registry: Registry, time_zone: str) -> Compiled:
    """`query`, which must fit `ticker`'s definition (`Query.check`), as one statement.
    `time_zone` is the query's time zone, for its plain dates and naive timestamps."""
    return Compiler(query, ticker, registry, time_zone).compiled()


@dataclass(frozen=True)
class Frame:
    """Points in the making: where they come from, the conditions they meet, and their columns.

    `dimensions` holds the dimensions the points still have, by name, in the ticker's order.
    """

    source: sa.FromClause
    dimensions: Mapping[str, Column]
    ref_ts: Column
    value: Column
    conditions: tuple[Column, ...] = ()

    def where(self, *conditions: Column) -> Frame:
        """The same points, also meeting `conditions`."""
        return dataclasses.replace(self, conditions=self.conditions + conditions)

    def columns(self) -> list[sa.Label[Any]]:
        """The frame's columns, named: the dimensions, then `ref_ts` and `value`."""
        return [
            *(column.label(name) for name, column in self.dimensions.items()),
            self.ref_ts.label("ref_ts"),
            self.value.label("value"),
        ]

    def select(self) -> sa.Select[Any]:
        """The points, as a statement that returns `columns()`."""
        return sa.select(*self.columns()).select_from(self.source).where(*self.conditions)


class Compiler:
    """Compiles one query against its ticker's definition."""

    def __init__(self, query: Query, ticker: Ticker, registry: Registry, time_zone: str) -> None:
        self.query = query
        self.ticker = ticker
        self.registry = registry
        self.time_zone = time_zone
        self.entities: dict[str, sa.FromClause] = {}
        """The registry's `entity` table, joined for each entity dimension, by its name."""

    def compiled(self) -> Compiled:
        """The query as one statement: each stage, in the order the spec evaluates them."""
        frame = self.points()
        frame = self.range(frame)
        frame = self.issue_mode(frame)
        frame = self.under(frame)
        frame = self.dimension_operations(frame)
        frame = self.resample(frame)
        return self.output(frame)

    def points(self) -> Frame:
        """Every point of the ticker's series, with a column per dimension."""
        tables = self.registry.timeseries_tables
        series, ticker = tables.series, tables.ticker
        settings = self.registry.settings
        data = data_table(
            settings.TIMESERIES_SCHEMA,
            self.ticker.data_table,
            self.ticker.value_type,
            self.ticker.time_axis_mode,
        )
        source: sa.FromClause = series
        dimensions: dict[str, Column] = {}
        for position, dimension in enumerate(self.ticker.dimensions, start=1):
            value = series.c.dimension_values[position]
            if isinstance(dimension, EntityDimension):
                entity = self.registry.tables.entity.alias(f"entity_{position}")
                source = source.join(entity, entity.c.id == sa.cast(value, sa.BigInteger))
                self.entities[dimension.name] = entity
                value = entity.c.key
            dimensions[dimension.name] = value
        source = source.join(data, data.c.series_id == series.c.id)
        ticker_id = sa.select(ticker.c.id).where(ticker.c.code == self.ticker.code)
        return Frame(source, dimensions, data.c.ref_ts, data.c.value).where(
            series.c.ticker_id == ticker_id.scalar_subquery()
        )

    def range(self, frame: Frame) -> Frame:
        """The points whose `ref_ts` is in the query's range."""
        query = self.query
        if query.from_ is not None:
            frame = frame.where(frame.ref_ts >= instant(query.from_, self.time_zone))
        if query.until is not None:
            until = instant(query.until, self.time_zone)
            before = frame.ref_ts <= until if query.until_inclusive else frame.ref_ts < until
            frame = frame.where(before)
        return frame

    def issue_mode(self, frame: Frame) -> Frame:
        """On a double axis, the issue of each point that the query reads. Single-axis points
        have one issue each."""
        return frame

    def under(self, frame: Frame) -> Frame:
        """The points of the entities that the entity dimensions' `under` selectors select. No
        operation has a selector yet."""
        return frame

    def dimension_operations(self, frame: Frame) -> Frame:
        """Each dimension's operation applied to the points, in the order of the dimensions."""
        for dimension in self.ticker.dimensions:
            operation = self.query.dimensions[dimension.name]
            match operation:
                case Filter():
                    frame = self.filter(frame, dimension.name, operation)
        return frame

    def filter(self, frame: Frame, name: str, operation: Filter) -> Frame:
        """The points whose value of the dimension `name` is one of `operation`'s."""
        entity = self.entities.get(name)
        if entity is None:
            return frame.where(frame.dimensions[name].in_(operation.filter))
        ids = [value for value in operation.filter if isinstance(value, int)]
        keys = [value for value in operation.filter if isinstance(value, str)]
        return frame.where(sa.or_(entity.c.id.in_(ids), entity.c.key.in_(keys)))

    def resample(self, frame: Frame) -> Frame:
        """The points in buckets of `ref_ts`. A query without resampling keeps them as they
        are."""
        return frame

    def output(self, frame: Frame) -> Compiled:
        """The points in the long format: a column per dimension left, then `ref_ts` and `value`,
        ordered by the dimensions' columns, then `ref_ts`."""
        order = [sa.collate(column, "C") for column in frame.dimensions.values()]
        statement = frame.select().order_by(*order, frame.ref_ts)
        return Compiled(statement, (*frame.dimensions, "ref_ts", "value"))
