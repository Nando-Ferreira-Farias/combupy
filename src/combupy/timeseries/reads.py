"""Reading queries: `read_points(query)` runs a query as one SQL statement, and returns a
`QueryResult`.

It reads the ticker's definition, checks the query against it (`QueryError`), compiles it
(`combupy.timeseries.compiler`) and runs the statement. The result's timestamps are in the
query's time zone, or TIME_ZONE.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from combupy.text import listed
from combupy.timeseries.catalog import transaction
from combupy.timeseries.compiler import compile_query
from combupy.timeseries.definitions import Ticker
from combupy.timeseries.query_model import Query, QueryError

if TYPE_CHECKING:
    from combupy.timeseries.builder import QueryBuilder

TIMESTAMP_COLUMNS = ("ref_ts", "issue_ts")
"""The result's columns that hold instants."""


@dataclass(frozen=True)
class QueryResult:
    """What a query reads: records of values in the columns `names`, in the long format, or in
    the wide format if the query pivots dimensions.

    Timestamps are in `time_zone`.
    """

    ticker: Ticker
    """The definition of the ticker that was read."""
    time_zone: str
    """The query's time zone."""
    names: tuple[str, ...]
    """The names of the columns. In the long format: one per dimension left, then `ref_ts` and
    `value`. In the wide format: one per dimension left that isn't pivoted, then `ref_ts`, then
    the pivoted columns."""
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


def read_points(query: Query | QueryBuilder) -> QueryResult:
    """Read `query`, built with `combupy.timeseries.query` or as a `Query` model.

    Raises `LookupError` if there is no ticker by its code, and `QueryError` if the query doesn't
    fit the ticker's definition.
    """
    model = query if isinstance(query, Query) else query.model
    with transaction() as catalog:
        ticker = catalog.get(model.ticker)
        model.check(ticker)
        time_zone = model.time_zone or catalog.registry.settings.TIME_ZONE
        compiled = compile_query(model, ticker, catalog.registry, time_zone)
        rows = catalog.connection.execute(compiled.statement).all()
    zone = ZoneInfo(time_zone)
    instants = [i for i, name in enumerate(compiled.names) if name in TIMESTAMP_COLUMNS]
    records = [_local(tuple(row), instants, zone) for row in rows]
    if compiled.pivoted:
        wide = _wide(ticker.code, compiled.names, records, compiled.pivoted)
        return QueryResult(ticker, time_zone, *wide)
    return QueryResult(ticker, time_zone, compiled.names, records)


def _wide(
    ticker: str, names: Sequence[str], records: Sequence[tuple[Any, ...]], pivoted: Sequence[str]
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
        raise QueryError(ticker, [f"pivoting gives more than one column {listed(clashes)}"])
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
