"""Reading queries: `read_points(query)` runs a query as one SQL statement, and returns a
`QueryResult`.

It reads the ticker's definition, checks the query against it (`QueryError`), compiles it
(`combupy.timeseries.compiler`) and runs the statement. The result's timestamps are in the
query's time zone, or TIME_ZONE.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from combupy.timeseries.catalog import transaction
from combupy.timeseries.compiler import compile_query
from combupy.timeseries.definitions import Ticker
from combupy.timeseries.query_model import Query

if TYPE_CHECKING:
    from combupy.timeseries.builder import QueryBuilder

TIMESTAMP_COLUMNS = ("ref_ts", "issue_ts")
"""The result's columns that hold instants."""


@dataclass(frozen=True)
class QueryResult:
    """What a query reads: records of values in the columns `names`, in the long format.

    Timestamps are in `time_zone`.
    """

    ticker: Ticker
    """The definition of the ticker that was read."""
    time_zone: str
    """The query's time zone."""
    names: tuple[str, ...]
    """The names of the columns: one per dimension left, then `ref_ts`, `issue_ts` when every
    issue of a double-axis ticker is read, and `value`."""
    records: Sequence[tuple[Any, ...]]
    """Each row's values, in the order of `names`."""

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
    return QueryResult(ticker, time_zone, compiled.names, records)


def _local(record: tuple[Any, ...], instants: Sequence[int], zone: ZoneInfo) -> tuple[Any, ...]:
    """`record`, with the instants at `instants` in `zone`."""
    if not instants:
        return record
    values = list(record)
    for i in instants:
        if isinstance(values[i], datetime):
            values[i] = values[i].astimezone(zone)
    return tuple(values)
