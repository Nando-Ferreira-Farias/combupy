"""Reading queries: `read_points(query)` runs a query as one SQL statement, and returns a
`QueryResult`.

It reads the ticker's definition, checks the query against it (`QueryError`), compiles it
(`combupy.timeseries.compiler`) and runs the statement. The result's `ref_ts` and `issue_ts` are in
the query's time zone, or TIME_ZONE. A result converts to rows, or to a pandas or a polars
DataFrame.

An `under` selector's hierarchy is checked with the query's definition, against the catalog. One
that names an entity the registry doesn't have selects nothing, so only a statement that reads no
rows is followed by a look for the entities, which raises `QueryError` if one is missing: a query
that reads rows stays one statement.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

import sqlalchemy as sa

from combupy.text import listed
from combupy.timeseries import frames
from combupy.timeseries.compiler import compile_query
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
        ticker = store.get(model.ticker)
        model.check(ticker, store.registry.catalog)
        time_zone = model.time_zone or store.registry.settings.TIME_ZONE
        compiled = compile_query(model, ticker, store.registry, time_zone)
        rows = store.connection.execute(compiled.statement).all()
        if not rows and (unknown := _unknown_under(model, ticker, store)):
            raise QueryError(ticker.code, unknown)
    zone = ZoneInfo(time_zone)
    instants = [i for i, name in enumerate(compiled.names) if name in INSTANT_COLUMNS]
    records = [_local(tuple(row), instants, zone) for row in rows]
    if compiled.pivoted:
        wide = _wide(ticker.code, compiled.names, records, compiled.pivoted)
        return QueryResult(ticker, time_zone, compiled.value_type, *wide)
    return QueryResult(ticker, time_zone, compiled.value_type, compiled.names, records)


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
    entity = store.registry.tables.entity
    given = [under.entity for _, under in selectors]
    ids = [value for value in given if isinstance(value, int)]
    keys = [value for value in given if isinstance(value, str)]
    found = store.connection.execute(
        sa.select(entity.c.id, entity.c.key).where(
            sa.or_(entity.c.id.in_(ids), entity.c.key.in_(keys))
        )
    )
    known = {value for row in found for value in row}
    problems = []
    for name, under in selectors:
        if under.entity not in known:
            problems.append(
                f"the dimension {name} can't select the entities under {under.entity}, since"
                " there is no such entity"
            )
    return problems


def _wide(
    code: str, names: Sequence[str], records: Sequence[tuple[Any, ...]], pivoted: Sequence[str]
) -> tuple[tuple[str, ...], list[tuple[Any, ...]], dict[str, dict[str, Any]]]:
    """The names, records and `columns` map of a wide result, from records that hold the
    columns `names`, then an array of each of the `pivoted` dimensions' values and one of the
    points' values. There is a column per combination of pivoted values, in the order of those
    values.

    Raises `QueryError` if two columns would have the same name: values that hold `|` can join
    alike, and a value can be named as one of the other columns."""
    keys = len(names)
    combinations: dict[str, tuple[str, ...]] = {}
    joined_alike: dict[str, None] = {}
    cells: list[dict[str, Any]] = []
    for record in records:
        *dimension_values, values = record[keys:]
        row = {}
        for i, value in enumerate(values):
            combination = tuple(str(each[i]) for each in dimension_values)
            column = "|".join(combination)
            if combinations.setdefault(column, combination) != combination:
                joined_alike[column] = None
            row[column] = value
        cells.append(row)
    if clashes := [*(name for name in names if name in combinations), *joined_alike]:
        raise QueryError(code, [f"pivoting gives more than one column {listed(clashes)}"])
    columns = sorted(combinations, key=combinations.__getitem__)
    return (
        (*names, *columns),
        [
            (*record[:keys], *(row.get(column) for column in columns))
            for record, row in zip(records, cells, strict=True)
        ],
        {column: dict(zip(pivoted, combinations[column], strict=True)) for column in columns},
    )


def _local(record: tuple[Any, ...], instants: Sequence[int], zone: ZoneInfo) -> tuple[Any, ...]:
    """`record`, with the instants at `instants` in `zone`."""
    if not instants:
        return record
    values = list(record)
    for i in instants:
        if isinstance(values[i], datetime):
            values[i] = values[i].astimezone(zone)
    return tuple(values)
