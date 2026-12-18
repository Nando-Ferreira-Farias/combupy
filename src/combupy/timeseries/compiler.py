"""The query compiler: a query, checked against its ticker's definition, as one SQL statement.

`compile_query(query, ticker, registry, time_zone)` gives a `Compiled`: the statement, the names of
the columns it returns, and a statement that counts its rows and lists a pivoted query's columns
before any row is read. `Compiler.compiled` applies the query in the order the spec evaluates it, a
method per stage:

1. `points`: the ticker's series, one column per dimension, joined to their points in the
   ticker's data table;
2. `range`: the `ref_ts` range;
3. `issue_mode`: on a double axis, which issues of each point are read: the one known at an
   instant (the default, at now), the one issued at an instant, or all of them;
4. `under`: the entities under a hierarchy node that entity dimensions select;
5. `dimension_operations`: each dimension's operation (filter, keep, reduce), and the values
   a pivot applies to. Reductions that share an aggregation are one step;
6. `resample`: buckets of `ref_ts`;
7. `output`: the long format, ordered by the dimensions' columns, then `ref_ts` (and `issue_ts`
   when every issue is read); or the wide format, with the pivoted dimensions' values as arrays
   that `reads` turns into columns. Beside it, the count of its rows, and in the wide format the
   combinations of pivoted values that name its columns.

Each stage takes a `Frame` and returns one. A frame is points in the making: where they come
from, the conditions they meet so far, and their columns. Stages that only select points add
conditions to the frame. A stage that groups points makes a statement of the frame it gets
(`Frame.select`, grouped), and returns a frame over that statement as a subquery, whose columns
the stages after it work on.

An entity dimension's column holds the entity's key. The values that operations give for it
(a filter's, an include, an exclude) match its id or its key.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from combupy.hierarchies import descendant_ids
from combupy.periods import PeriodError, instant
from combupy.registry import Registry
from combupy.timeseries.definitions import EntityDimension, Ticker, ValueType
from combupy.timeseries.query_model import (
    Aggregation,
    DimensionValue,
    Filter,
    IssuedAt,
    Keep,
    KnownAt,
    Pivot,
    Query,
    QueryError,
    Reduce,
    Under,
    Values,
)
from combupy.timeseries.tables import data_table, named_entity

type Column = sa.ColumnElement[Any]


@dataclass(frozen=True)
class Compiled:
    """A compiled query: its statement, and what its columns hold."""

    statement: sa.Select[Any]
    count: sa.Select[Any, Any]
    """A statement that returns one row, without reading the points: `rows`, how many rows
    `statement` returns, and in the wide format `combinations`, each combination of the pivoted
    dimensions' values in the result, as an array of them in the ticker's order, sorted (an array
    of arrays, NULL when there are none). In the long format, `combinations` is NULL."""
    names: tuple[str, ...]
    """The names of the columns the statement returns, or in the wide format, of those before
    the arrays."""
    value_type: ValueType
    """The type of the points' values: the ticker's, or what the last aggregation gives."""
    pivoted: tuple[str, ...] = ()
    """The pivoted dimensions, in the ticker's order. If there are any, the result is in the
    wide format: after the columns `names`, the statement returns an array of each pivoted
    dimension's values, then one of the points' values."""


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
    value_type: ValueType
    """The type of the points' values: the ticker's, or what the last aggregation gives."""
    conditions: tuple[Column, ...] = ()
    issue_ts: Column | None = None
    """The points' `issue_ts`, while they still have one: on a double axis, until the issue mode
    keeps one issue of each point, or for good with every issue."""

    def where(self, *conditions: Column) -> Frame:
        """The same points, also meeting `conditions`."""
        return dataclasses.replace(self, conditions=self.conditions + conditions)

    def columns(self) -> list[sa.Label[Any]]:
        """The frame's columns, named: the dimensions, then `ref_ts`, `issue_ts` while the points
        have one, and `value`."""
        issue_ts = [] if self.issue_ts is None else [self.issue_ts.label("issue_ts")]
        return [
            *(column.label(name) for name, column in self.dimensions.items()),
            self.ref_ts.label("ref_ts"),
            *issue_ts,
            self.value.label("value"),
        ]

    def names(self) -> tuple[str, ...]:
        """The names of `columns()`."""
        return tuple(column.name for column in self.columns())

    def select(self) -> sa.Select[Any]:
        """The points, as a statement that returns `columns()`."""
        return sa.select(*self.columns()).select_from(self.source).where(*self.conditions)

    def aggregated(self, aggregation: Aggregation, *, without: Collection[str] = ()) -> Frame:
        """The points with the dimensions `without` aggregated away: one point for each value of
        the other columns, whose value aggregates theirs with `aggregation`."""
        points = self.select().subquery()
        keys = [column for column in points.c if column.name not in {*without, "value"}]
        grouped = sa.select(*keys, aggregate(aggregation, points.c.value).label("value"))
        statement = grouped.group_by(*keys).subquery()
        return Frame(
            statement,
            {name: statement.c[name] for name in self.dimensions if name in statement.c},
            statement.c.ref_ts,
            statement.c.value,
            aggregated_type(aggregation, self.value_type),
            issue_ts=statement.c.get("issue_ts"),
        )


def aggregate(aggregation: Aggregation, value: Column) -> Column:
    """`value` aggregated with `aggregation`. NULL values are ignored, and only NULL values give
    NULL, even when counted. The sum, minimum and maximum of a type are of that type, a count is
    an integer, and the mean of integers a float."""
    integer = isinstance(value.type, sa.Integer)
    match aggregation:
        case "sum":
            total = sa.func.sum(value, type_=value.type)
            # PostgreSQL sums integers as numeric.
            return sa.cast(total, sa.BigInteger) if integer else total
        case "mean":
            if integer:
                value = sa.cast(value, sa.Double)
            return sa.func.avg(value, type_=value.type)
        case "min":
            return sa.func.min(value, type_=value.type)
        case "max":
            return sa.func.max(value, type_=value.type)
        case "count":
            return sa.func.nullif(sa.func.count(value), 0, type_=sa.BigInteger)


def aggregated_type(aggregation: Aggregation, value_type: ValueType) -> ValueType:
    """The type of values of `value_type` aggregated with `aggregation`, as `aggregate` gives
    them."""
    match aggregation:
        case "count":
            return "int"
        case "mean":
            return "numeric" if value_type == "numeric" else "float"
        case _:
            return value_type


class Compiler:
    """Compiles one query against its ticker's definition."""

    def __init__(self, query: Query, ticker: Ticker, registry: Registry, time_zone: str) -> None:
        self.query = query
        self.ticker = ticker
        self.registry = registry
        self.time_zone = time_zone
        self.entities: dict[str, sa.FromClause] = {}
        """The registry's `entity` table, joined for each entity dimension, by its name."""

    def instant(self, value: str, field: str) -> datetime:
        """The instant `value`, the query's `field`, means in the query's time zone. Raises
        `QueryError` for one beyond the years a timestamp holds, as a local date of year 1 east
        of UTC is: the query model reads an instant's text, but not in the query's time zone."""
        try:
            return instant(value, self.time_zone)
        except PeriodError as error:
            raise QueryError(self.query.ticker, [f"{field}: {error}"]) from None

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
        series = tables.series
        settings = self.registry.settings
        data = data_table(settings.TIMESERIES_SCHEMA, self.ticker.storage)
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
        self.data = data
        """The ticker's data table, which the issue mode reads again for later issues."""
        issue_ts = data.c.issue_ts if self.ticker.time_axis_mode == "double" else None
        value_type = self.ticker.value_type
        return Frame(
            source, dimensions, data.c.ref_ts, data.c.value, value_type, issue_ts=issue_ts
        ).where(series.c.ticker_id == tables.ticker_id(self.ticker.code))

    def range(self, frame: Frame) -> Frame:
        """The points whose `ref_ts` is in the query's range."""
        query = self.query
        if query.from_ is not None:
            frame = frame.where(frame.ref_ts >= self.instant(query.from_, "from"))
        if query.until is not None:
            until = self.instant(query.until, "until")
            before = frame.ref_ts <= until if query.until_inclusive else frame.ref_ts < until
            frame = frame.where(before)
        return frame

    def issue_mode(self, frame: Frame) -> Frame:
        """On a double axis, the issues of each point that the query reads: the one known at an
        instant (by default now), the one issued at an instant, or every issue, which keeps
        `issue_ts` as a column. Single-axis points have one issue each."""
        issue_ts = frame.issue_ts
        if issue_ts is None:
            return frame
        match self.query.issue:
            case "all":
                return frame
            case IssuedAt(at=at):
                frame = frame.where(issue_ts == self.instant(at, "issue.at"))
            case KnownAt(known_at=known_at):
                frame = self.known_at(frame, issue_ts, self.instant(known_at, "issue.known_at"))
            case "known_at" | None:
                frame = self.known_at(frame, issue_ts, sa.func.now())
        return dataclasses.replace(frame, issue_ts=None)

    def known_at(self, frame: Frame, issue_ts: Column, known_at: datetime | Column) -> Frame:
        """The points issued at or before `known_at`, without a later issue of the same series
        and `ref_ts` issued then too."""
        data = self.data
        later = data.alias("later")
        superseded = sa.exists().where(
            later.c.series_id == data.c.series_id,
            later.c.ref_ts == data.c.ref_ts,
            later.c.issue_ts > issue_ts,
            later.c.issue_ts <= known_at,
        )
        return frame.where(issue_ts <= known_at, ~superseded)

    def under(self, frame: Frame) -> Frame:
        """The points of the entities that the entity dimensions' `under` selectors select: for
        each, the entities below its entity in its hierarchy's tree at its as-of instant (by
        default now, by the database's clock)."""
        for position, dimension in enumerate(self.ticker.dimensions, start=1):
            selector = self.query.dimensions[dimension.name].under
            if selector is not None:
                below = self.below(selector, name=f"under_{position}", dimension=dimension.name)
                frame = frame.where(self.entities[dimension.name].c.id.in_(below))
        return frame

    def below(self, selector: Under, name: str, dimension: str) -> sa.Select[tuple[int]]:
        """The ids of the entities that `selector`, the `under` selector of `dimension`, selects,
        as a statement whose common table expressions are named after `name`. The entity's key is
        looked up inside it."""
        entity = self.registry.tables.entity
        start: int | Column
        if isinstance(selector.entity, int):
            start = selector.entity
        else:
            start = sa.select(entity.c.id).where(entity.c.key == selector.entity).scalar_subquery()
        as_of: datetime | Column = (
            sa.func.now()
            if selector.as_of is None
            else self.instant(selector.as_of, f"dimensions.{dimension}.under.as_of")
        )
        return descendant_ids(self.registry, selector.hierarchy, start, as_of, name=name)

    def dimension_operations(self, frame: Frame) -> Frame:
        """Each dimension's operation applied to the points. First, the points of the values
        each operation applies to, while every dimension is a column of the points; then the
        reductions: in one step over all the points when they share an aggregation, and
        otherwise one dimension at a time, in the order of the dimensions."""
        for dimension in self.ticker.dimensions:
            operation = self.query.dimensions[dimension.name]
            match operation:
                case Filter():
                    frame = frame.where(self.matching(frame, dimension.name, operation.filter))
                case Keep(keep=values) | Pivot(pivot=values):
                    frame = self.values(frame, dimension.name, values)
                case Reduce():
                    frame = self.values(frame, dimension.name, operation)
        reductions = {
            dimension.name: operation.reduce
            for dimension in self.ticker.dimensions
            if isinstance(operation := self.query.dimensions[dimension.name], Reduce)
        }
        if len(set(reductions.values())) == 1:
            return frame.aggregated(next(iter(reductions.values())), without=reductions)
        for name, aggregation in reductions.items():
            frame = frame.aggregated(aggregation, without=[name])
        return frame

    def values(self, frame: Frame, name: str, values: Values) -> Frame:
        """The points whose value of the dimension `name` is one of the values `values` gives."""
        if values.include is not None:
            frame = frame.where(self.matching(frame, name, values.include))
        if values.exclude is not None:
            frame = frame.where(sa.not_(self.matching(frame, name, values.exclude)))
        return frame

    def matching(self, frame: Frame, name: str, values: Sequence[DimensionValue]) -> Column:
        """Whether a point's value of the dimension `name` is one of `values`. An entity
        dimension's values match an entity's id or its key."""
        entity = self.entities.get(name)
        if entity is None:
            return frame.dimensions[name].in_(values)
        return named_entity(entity, values)

    def resample(self, frame: Frame) -> Frame:
        """The points in buckets of `ref_ts`: one point for each bucket and value of the other
        columns, at the bucket's start, whose value aggregates theirs. Buckets follow the local
        calendar of the query's time zone. A query without resampling keeps the points as they
        are."""
        resample = self.query.resample
        if resample is None:
            return frame
        bucket = sa.func.time_bucket(
            sa.cast(resample.every, postgresql.INTERVAL),
            frame.ref_ts,
            self.time_zone,
            type_=frame.ref_ts.type,
        )
        return dataclasses.replace(frame, ref_ts=bucket).aggregated(resample.agg)

    def output(self, frame: Frame) -> Compiled:
        """The points in the long format, or in the wide format if any dimension is pivoted.

        The long format has a column per dimension left, then `ref_ts`, `issue_ts` when every
        issue is read, and `value`, ordered by the dimensions' columns, then `ref_ts` and
        `issue_ts`. The wide format has a row per value of the other columns, ordered the same
        way, with an array of each pivoted dimension's values and one of the points' values:
        `reads` turns them into columns."""
        pivoted = tuple(
            name for name in frame.dimensions if isinstance(self.query.dimensions[name], Pivot)
        )
        points = frame.select().subquery("points")
        if not pivoted:
            by_dimension = [sa.collate(column, "C") for column in frame.dimensions.values()]
            issue_ts = [] if frame.issue_ts is None else [frame.issue_ts]
            statement = frame.select().order_by(*by_dimension, frame.ref_ts, *issue_ts)
            count: sa.Select[Any, Any] = sa.select(
                sa.func.count().label("rows"), sa.null().label("combinations")
            ).select_from(points)
            return Compiled(statement, count, frame.names(), frame.value_type)
        keys = [column for column in points.c if column.name not in (*pivoted, "value")]
        within = [sa.collate(points.c[name], "C") for name in pivoted]
        arrays = [
            sa.func.array_agg(postgresql.aggregate_order_by(points.c[name], *within))
            for name in (*pivoted, "value")
        ]
        order: list[Column] = [
            sa.collate(key, "C") if key.name in frame.dimensions else key for key in keys
        ]
        statement = sa.select(*keys, *arrays).group_by(*keys).order_by(*order)
        return Compiled(
            statement,
            self.count(points, keys, pivoted),
            tuple(key.name for key in keys),
            frame.value_type,
            pivoted,
        )

    def count(
        self, points: sa.Subquery, keys: Sequence[Column], pivoted: Sequence[str]
    ) -> sa.Select[Any, Any]:
        """The count of the wide format's rows, one per value of the `keys` of `points`, and the
        combinations of values of the `pivoted` dimensions, sorted as the columns are."""
        rows = sa.select(*keys).group_by(*keys).subquery("rows")
        found = sa.select(*(points.c[name] for name in pivoted)).distinct().subquery("found")
        combination = postgresql.array([found.c[name] for name in pivoted])
        in_order = [sa.collate(found.c[name], "C") for name in pivoted]
        combinations = sa.func.array_agg(postgresql.aggregate_order_by(combination, *in_order))
        return sa.select(
            sa.select(sa.func.count()).select_from(rows).scalar_subquery().label("rows"),
            sa.select(combinations).scalar_subquery().label("combinations"),
        )
