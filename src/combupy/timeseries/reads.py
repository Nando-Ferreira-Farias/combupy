"""Reading queries: `read_points(query)` runs a query as one SQL statement, and returns a
`QueryResult`. `read_batches(query, size)` reads the same rows a batch at a time, for results too
large to hold at once, and `count_points(query)` counts them without reading them.

Each reads the ticker's definition, checks the query against it (`QueryError`) and compiles it
(`combupy.timeseries.compiler`). `read_points` runs the statement. The result's `ref_ts` and
`issue_ts` are in the query's time zone, or TIME_ZONE. A result converts to rows, or to a pandas or
a polars DataFrame.

A batched read runs the compiled count first, which also lists a pivoted query's columns, so that
it knows its rows and its columns before its first batch, then reads the statement through a
server-side cursor, a batch at a time, in a transaction that sees the database as the count did.
`count_points` runs the count alone.

An `under` selector's hierarchy is checked with the query's definition, against the catalog. One
that names an entity the registry doesn't have selects nothing, so only a statement that reads no
rows is followed by a look for the entities, which raises `QueryError` if one is missing: a query
that reads rows stays one statement.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import datetime
from types import TracebackType
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

import sqlalchemy as sa

from combupy.conf import positive_integer
from combupy.text import listed
from combupy.timeseries import frames
from combupy.timeseries.compiler import Compiled, compile_query
from combupy.timeseries.definitions import Ticker, ValueType
from combupy.timeseries.query_model import Query, QueryError
from combupy.timeseries.store import TickerStore, transaction

if TYPE_CHECKING:
    import pandas
    import polars

    from combupy.timeseries.builder import QueryBuilder

INSTANT_COLUMNS = ("ref_ts", "issue_ts")
"""The result's columns that hold instants."""


@dataclass(frozen=True)
class QueryResult:
    """What a query reads: records of values in the columns `names`, in the long format, or in
    the wide format if the query pivots dimensions.

    Its `ref_ts` and `issue_ts` are in `time_zone`.
    """

    ticker: Ticker
    """The definition of the ticker that was read."""
    time_zone: str
    """The query's time zone."""
    value_type: ValueType
    """The type of the points' values: the ticker's, or what the query's last aggregation gives:
    an int for `count`, and for `mean` a float, or a decimal on a `numeric` ticker."""
    names: tuple[str, ...]
    """The names of the columns. In the long format: one per dimension left, then `ref_ts`,
    `issue_ts` when every issue of a double-axis ticker is read, and `value`. In the wide format:
    one per dimension left that isn't pivoted, then `ref_ts` (and `issue_ts`), then the pivoted
    columns."""
    records: Sequence[tuple[Any, ...]]
    """Each row's values, in the order of `names`. A pivoted column without a point in a row
    holds None there."""
    columns: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    """In the wide format, the pivoted columns' dimension values: by column name, each pivoted
    dimension's value, by the dimension's name, in the ticker's order. A column is named after
    those values, joined by `|`. Empty in the long format."""

    def rows(self) -> list[dict[str, Any]]:
        """Each row, as a dict of its values by column name."""
        return [dict(zip(self.names, record, strict=True)) for record in self.records]

    def to_pandas(self) -> pandas.DataFrame:
        """The rows as a pandas DataFrame, with the columns `names`. Raises
        `ModuleNotFoundError` if pandas is not installed.

        Each column's dtype follows its values: float64, Int64, object (of Decimals), boolean,
        str, and datetime64[us, `time_zone`] for `ref_ts` and `issue_ts`. Missing values are NaN,
        NA or NaT. A column with no values (none read, or only NULLs) is typed as `value_type`, or
        as text for a dimension."""
        return frames.pandas_frame(self._columns(), self.time_zone)

    def to_polars(self) -> polars.DataFrame:
        """The rows as a polars DataFrame, with the columns `names`. Raises
        `ModuleNotFoundError` if polars is not installed.

        Each column's type follows its values: Float64, Int64, Decimal, Boolean, String, and
        Datetime("us", `time_zone`) for `ref_ts` and `issue_ts`. Missing values are null. A column
        with no values (none read, or only NULLs) is typed as `value_type`, or as text for a
        dimension."""
        return frames.polars_frame(self._columns(), self.time_zone)

    def _columns(self) -> list[frames.Column]:
        """The result's columns, each with the type of its values. The type depends only on the
        column's name and values (and `value_type`, for a column without values), so that a wide
        result converts as a long one does."""
        dimensions = {dimension.name for dimension in self.ticker.dimensions}
        by_column = list(zip(*self.records, strict=True)) or [() for _ in self.names]
        columns = []
        for name, values in zip(self.names, by_column, strict=True):
            if name in INSTANT_COLUMNS:
                column_type: frames.ColumnType = "instant"
            else:
                given = frames.column_type(values)
                fallback = "text" if name in dimensions else self.value_type
                column_type = given or fallback
            columns.append(frames.Column(name, column_type, values))
        return columns


def read_points(query: Query | QueryBuilder) -> QueryResult:
    """Read `query`, built with `combupy.timeseries.query` or as a `Query` model.

    Raises `LookupError` if there is no ticker by its code, and `QueryError` if the query doesn't
    fit the ticker's definition, or if an `under` selector names a hierarchy or an entity that
    the registry doesn't have.
    """
    model = query if isinstance(query, Query) else query.model
    with transaction() as store:
        ticker, time_zone, compiled = _compiled(model, store)
        rows = store.connection.execute(compiled.statement).all()
        if not rows and (unknown := _unknown_under(model, ticker, store)):
            raise QueryError(ticker.code, unknown)
    localized = _Localized(compiled.names, time_zone)
    records = [localized.record(row) for row in rows]
    if compiled.pivoted:
        keys = len(compiled.names)
        combinations = [found for record in records for found in _found(record, keys)]
        pivot = _Pivot.of(ticker.code, compiled.names, combinations, compiled.pivoted)
        wide = [pivot.record(record) for record in records]
        return QueryResult(ticker, time_zone, compiled.value_type, pivot.names, wide, pivot.columns)
    return QueryResult(ticker, time_zone, compiled.value_type, compiled.names, records)


@dataclass(frozen=True)
class PointCount:
    """How many rows a query reads, and in the wide format, its columns."""

    rows: int
    """The number of rows: of points in the long format, and in the wide format, of values of the
    columns that aren't pivoted."""
    columns: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    """In the wide format, the pivoted columns' dimension values, as in `QueryResult.columns`.
    Empty in the long format."""


def count_points(query: Query | QueryBuilder) -> PointCount:
    """How many rows `read_points(query)` reads, and in the wide format its columns, from one
    statement that reads no points. Raises the errors `read_points` raises."""
    model = query if isinstance(query, Query) else query.model
    with transaction() as store:
        counted = _Counted.of(model, store)
    return PointCount(counted.rows, counted.pivot.columns if counted.pivot else {})


class BatchedResult:
    """What a query reads, a batch of records at a time: iterating it gives each batch, a list of
    records as `QueryResult.records` holds them, in the same order. It is read once.

    Its columns and its number of rows are known before the first batch. The read holds a
    connection to the database, in a transaction, until it is closed: use it in a `with`
    statement, or call `close`.
    """

    def __init__(self, counted: _Counted, rows: sa.CursorResult[Any], stack: ExitStack) -> None:
        self.ticker = counted.ticker
        """The definition of the ticker that is read."""
        self.time_zone = counted.time_zone
        """The query's time zone, which the records' `ref_ts` and `issue_ts` are in."""
        self.value_type = counted.compiled.value_type
        """The type of the points' values, as in `QueryResult.value_type`."""
        self.names = counted.pivot.names if counted.pivot else counted.compiled.names
        """The names of the columns, as in `QueryResult.names`."""
        self.columns = counted.pivot.columns if counted.pivot else {}
        """In the wide format, the pivoted columns' dimension values, as in
        `QueryResult.columns`."""
        self.rows = counted.rows
        """How many records the batches hold in all."""
        self._localized = _Localized(counted.compiled.names, counted.time_zone)
        self._pivot = counted.pivot
        self._result = rows
        self._stack = stack

    def __iter__(self) -> Iterator[list[tuple[Any, ...]]]:
        localized, pivot = self._localized, self._pivot
        for partition in self._result.partitions():
            records = [localized.record(row) for row in partition]
            yield [pivot.record(record) for record in records] if pivot else records

    def close(self) -> None:
        """End the read, and give its connection back. Closing it again does nothing."""
        self._stack.close()

    def __enter__(self) -> BatchedResult:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._stack.__exit__(kind, error, traceback)


def read_batches(query: Query | QueryBuilder, size: int = 10_000) -> BatchedResult:
    """Start reading `query` a batch of at most `size` records at a time, holding one batch in
    memory: the rows `read_points(query)` reads, in the same order.

    It counts the rows and lists a pivoted query's columns before it returns, in one statement,
    and its batches read the database as it was then. Raises `ValueError` if `size` isn't a whole
    number above zero, and the errors `read_points` raises, before any batch is read.
    """
    positive_integer(size)
    model = query if isinstance(query, Query) else query.model
    with ExitStack() as stack:
        store = stack.enter_context(transaction(snapshot=True))
        counted = _Counted.of(model, store)
        statement = counted.compiled.statement.execution_options(yield_per=size)
        rows = store.connection.execute(statement)
        stack.callback(rows.close)
        return BatchedResult(counted, rows, stack.pop_all())


@dataclass(frozen=True)
class _Counted:
    """A query, checked, compiled and counted."""

    ticker: Ticker
    time_zone: str
    compiled: Compiled
    rows: int
    pivot: _Pivot | None
    """How the wide format's records are made, or None in the long format."""

    @classmethod
    def of(cls, query: Query, store: TickerStore) -> _Counted:
        """`query`, counted on `store`. Raises the errors `read_points` raises."""
        ticker, time_zone, compiled = _compiled(query, store)
        rows, combinations = store.connection.execute(compiled.count).one()
        if not rows and (unknown := _unknown_under(query, ticker, store)):
            raise QueryError(ticker.code, unknown)
        pivot = None
        if compiled.pivoted:
            found = [tuple(combination) for combination in combinations or ()]
            pivot = _Pivot.of(ticker.code, compiled.names, found, compiled.pivoted)
        return cls(ticker, time_zone, compiled, rows, pivot)


def _compiled(query: Query, store: TickerStore) -> tuple[Ticker, str, Compiled]:
    """The ticker of `query`, the query's time zone, and the query compiled, once it is checked
    against the ticker's definition."""
    ticker = store.get(query.ticker)
    query.check(ticker, store.registry.catalog)
    time_zone = query.time_zone or store.registry.settings.TIME_ZONE
    return ticker, time_zone, compile_query(query, ticker, store.registry, time_zone)


def _unknown_under(query: Query, ticker: Ticker, store: TickerStore) -> list[str]:
    """The entities (by id or key) that the `under` selectors of `query` name and the registry
    doesn't have, in the order of `ticker`'s dimensions."""
    selectors = [
        (dimension.name, under)
        for dimension in ticker.dimensions
        if (under := query.dimensions[dimension.name].under) is not None
    ]
    if not selectors:
        return []
    known = store.known_entities([under.entity for _, under in selectors])
    problems = []
    for name, under in selectors:
        if under.entity not in known:
            problems.append(
                f"the dimension {name} can't select the entities under {under.entity}, since"
                " there is no such entity"
            )
    return problems


@dataclass(frozen=True)
class _Pivot:
    """How the records of a wide result are made from the statement's: those hold the columns
    that aren't pivoted, then an array of each pivoted dimension's values and one of the points'
    values. There is a column per combination of pivoted values, in the order of those values."""

    keys: int
    """How many columns aren't pivoted."""
    names: tuple[str, ...]
    """The names of the wide result's columns."""
    columns: dict[str, dict[str, Any]]
    """The pivoted columns' dimension values, by column name."""
    positions: dict[tuple[str, ...], int]
    """The position among the pivoted columns of each combination of pivoted values."""

    @classmethod
    def of(
        cls,
        code: str,
        names: Sequence[str],
        combinations: Iterable[tuple[str, ...]],
        pivoted: Sequence[str],
    ) -> _Pivot:
        """The wide format of a query of the ticker `code` whose statement returns the columns
        `names`, then the arrays of the `pivoted` dimensions', where `combinations` are found.

        Raises `QueryError` if two columns would have the same name: values that hold `|` can
        join alike, and a value can be named as one of the other columns."""
        by_column: dict[str, tuple[str, ...]] = {}
        joined_alike: dict[str, None] = {}
        for combination in sorted(set(combinations)):
            column = "|".join(combination)
            if by_column.setdefault(column, combination) != combination:
                joined_alike[column] = None
        if clashes := [*(name for name in names if name in by_column), *joined_alike]:
            raise QueryError(code, [f"pivoting gives more than one column {listed(clashes)}"])
        columns = {
            column: dict(zip(pivoted, values, strict=True)) for column, values in by_column.items()
        }
        positions = {combination: i for i, combination in enumerate(by_column.values())}
        return cls(len(names), (*names, *by_column), columns, positions)

    def record(self, record: tuple[Any, ...]) -> tuple[Any, ...]:
        """The wide record of a `record` of the statement. A column without a point in it holds
        None."""
        cells: list[Any] = [None] * len(self.positions)
        for combination, value in zip(_found(record, self.keys), record[-1], strict=True):
            cells[self.positions[combination]] = value
        return (*record[: self.keys], *cells)


def _found(record: tuple[Any, ...], keys: int) -> Iterator[tuple[str, ...]]:
    """The combination of pivoted values of each point in a `record` of a wide statement, from
    the arrays after its first `keys` columns."""
    *dimension_values, _ = record[keys:]
    return zip(*([str(value) for value in each] for each in dimension_values), strict=True)


class _Localized:
    """The records of a statement that returns the columns `names`, with their instants in
    `time_zone`."""

    def __init__(self, names: Sequence[str], time_zone: str) -> None:
        self.instants = [i for i, name in enumerate(names) if name in INSTANT_COLUMNS]
        self.zone = ZoneInfo(time_zone)

    def record(self, row: Sequence[Any]) -> tuple[Any, ...]:
        """`row`, with its instants in the time zone."""
        values = list(row)
        for i in self.instants:
            if isinstance(values[i], datetime):
                values[i] = values[i].astimezone(self.zone)
        return tuple(values)
