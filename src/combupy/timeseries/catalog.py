"""The time-series catalog: the tickers, with their dimensions, as the database holds them.

`create_ticker`, `get_ticker`, `tickers` and `update_ticker` each run in a transaction of their
own. `TickerCatalog` does the same on a connection that the caller's transaction owns, so that
one transaction can change several tickers, or change tickers and write points.

Ticker changes serialize on a lock per ticker (`TickerCatalog.lock`), taken by code, so that a
ticker can be locked before it exists. A transaction that changes several tickers locks them in
the order of their codes before anything else it does to them. Reads take no lock.
"""

from __future__ import annotations

import dataclasses
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager

import sqlalchemy as sa

from combupy.conf import SettingsError
from combupy.registry import Registry, current
from combupy.timeseries.data_tables import DataTables
from combupy.timeseries.definitions import (
    Dimension,
    EntityDimension,
    Ticker,
    TickerError,
    ValueDimension,
    problems,
)


def create_ticker(ticker: Ticker) -> Ticker:
    """Create `ticker`, and return its definition as the catalog holds it.

    The first ticker that names a data table creates it. Raises `TickerError` with every problem,
    creating nothing, if the definition is wrong, if a ticker has the code already, or if the data
    table exists and holds another kind of point.
    """
    with transaction() as catalog:
        return catalog.create(ticker)


def get_ticker(code: str) -> Ticker:
    """The definition of the ticker `code`. Raises `LookupError` if there is none."""
    with transaction() as catalog:
        return catalog.get(code)


def tickers() -> list[Ticker]:
    """The definitions of every ticker, ordered by code."""
    with transaction() as catalog:
        return catalog.all()


def update_ticker(
    code: str, *, name: str | None = None, description: str | None = None, unit: str | None = None
) -> Ticker:
    """Change the labels of the ticker `code` that are given, and return its new definition.

    Raises `LookupError` if there is no ticker `code`, and `TickerError` if a label is wrong.
    """
    with transaction() as catalog:
        return catalog.update(code, name=name, description=description, unit=unit)


@contextmanager
def transaction() -> Iterator[TickerCatalog]:
    """The current registry's time-series catalog, in a transaction of its own: what the
    public functions of the time-series API each run in.

    Raises `SettingsError` if time series are off."""
    registry = current()
    if not registry.settings.TIMESERIES:
        raise SettingsError("time series are off: turn TIMESERIES on, then run migrate")
    with registry.engine.begin() as connection:
        yield TickerCatalog(connection, registry)


class TickerCatalog:
    """The time-series catalog of a registry, on a connection, inside its transaction."""

    def __init__(self, connection: sa.Connection, registry: Registry) -> None:
        self.connection = connection
        self.registry = registry
        self.tables = registry.timeseries_tables
        settings = registry.settings
        self.data_tables = DataTables(
            connection, settings.TIMESERIES_SCHEMA, settings.TIMESERIES_CHUNK_INTERVAL
        )

    def lock(self, code: str, *, shared: bool = False) -> None:
        """Wait for other transactions that hold the ticker `code`'s lock to end, then hold it
        until this one ends: shared, alongside other shared holders, or else alone.

        The lock is per time-series schema, and in the two-int4 key space of advisory locks, so
        it never blocks the sync lock or another ticker's.
        """
        take = sa.func.pg_advisory_xact_lock_shared if shared else sa.func.pg_advisory_xact_lock
        schema = sa.func.hashtext(f"combupy.ticker:{self.tables.schema}")
        self.connection.execute(sa.select(take(schema, sa.func.hashtext(code))))

    def create(self, ticker: Ticker) -> Ticker:
        """See `create_ticker`."""
        ticker = ticker.normalized()
        if found := problems(ticker, self.registry.catalog):
            raise TickerError(ticker.code, found)
        self.lock(ticker.code)
        if self._find(ticker.code) is not None:
            raise TickerError(ticker.code, ["there is a ticker with this code already"])
        if found := self.data_tables.provide(ticker):
            raise TickerError(ticker.code, found)
        t = self.tables
        ticker_id = self.connection.execute(
            sa.insert(t.ticker)
            .values(
                code=ticker.code,
                name=ticker.name,
                description=ticker.description,
                unit=ticker.unit,
                value_type=ticker.value_type,
                time_axis_mode=ticker.time_axis_mode,
                data_table=ticker.data_table,
            )
            .returning(t.ticker.c.id)
        ).scalar_one()
        if ticker.dimensions:
            self.connection.execute(
                sa.insert(t.ticker_dimension).values(
                    [
                        self._dimension_row(ticker_id, position, dimension)
                        for position, dimension in enumerate(ticker.dimensions, start=1)
                    ]
                )
            )
        return self.get(ticker.code)

    def get(self, code: str) -> Ticker:
        """See `get_ticker`."""
        ticker = self._find(code)
        if ticker is None:
            raise LookupError(f"there is no ticker {code}")
        return ticker

    def all(self) -> list[Ticker]:
        """See `tickers`."""
        return self._read()

    def update(
        self,
        code: str,
        *,
        name: str | None = None,
        description: str | None = None,
        unit: str | None = None,
    ) -> Ticker:
        """See `update_ticker`."""
        self.lock(code)
        ticker = self.get(code)
        updated = dataclasses.replace(
            ticker,
            name=ticker.name if name is None else name,
            description=ticker.description if description is None else description,
            unit=ticker.unit if unit is None else unit,
        )
        if found := problems(updated, self.registry.catalog):
            raise TickerError(code, found)
        t = self.tables.ticker
        self.connection.execute(
            sa.update(t)
            .where(t.c.code == code)
            .values(name=updated.name, description=updated.description, unit=updated.unit)
        )
        return updated

    def _find(self, code: str) -> Ticker | None:
        return next(iter(self._read(code)), None)

    def _read(self, code: str | None = None) -> list[Ticker]:
        """The definitions of every ticker, or of the ticker `code`, ordered by code."""
        t = self.tables
        ticker, dimension = t.ticker, t.ticker_dimension
        entity_type = self.registry.tables.entity_type
        selected = sa.true() if code is None else ticker.c.code == code
        rows = self.connection.execute(sa.select(ticker).where(selected)).all()
        dimensions: defaultdict[int, list[Dimension]] = defaultdict(list)
        for row in self.connection.execute(
            sa.select(dimension.c.ticker_id, dimension.c.name, entity_type.c.code)
            .select_from(
                dimension.join(ticker).outerjoin(
                    entity_type, dimension.c.entity_type_id == entity_type.c.id
                )
            )
            .where(selected)
            .order_by(dimension.c.ticker_id, dimension.c.position)
        ):
            dimensions[row.ticker_id].append(
                ValueDimension(row.name)
                if row.code is None
                else EntityDimension(row.name, row.code)
            )
        definitions = [
            Ticker(
                code=row.code,
                name=row.name,
                value_type=row.value_type,
                time_axis_mode=row.time_axis_mode,
                data_table=row.data_table,
                dimensions=dimensions[row.id],
                description=row.description,
                unit=row.unit,
            )
            for row in rows
        ]
        return sorted(definitions, key=lambda definition: definition.code)

    def _dimension_row(
        self, ticker_id: int, position: int, dimension: Dimension
    ) -> dict[str, object]:
        row: dict[str, object] = {
            "ticker_id": ticker_id,
            "position": position,
            "name": dimension.name,
        }
        if isinstance(dimension, EntityDimension):
            entity_type = self.registry.tables.entity_type
            return row | {
                "kind": "entity",
                "entity_type_id": sa.select(entity_type.c.id)
                .where(entity_type.c.code == dimension.entity_type_code)
                .scalar_subquery(),
            }
        return row | {"kind": "value", "entity_type_id": None}
