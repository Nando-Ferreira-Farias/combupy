"""The ticker store: the tickers, with their dimensions, and their series, as the database holds
them.

`create_ticker`, `get_ticker`, `tickers`, `series_of`, `update_ticker`, `add_dimension`,
`delete_ticker`, `delete_series` and `delete_points` each run in a transaction of their own.
`TickerStore` does the same on a connection that the caller's transaction owns, so that one
transaction can change several tickers, or change tickers and write points.

Once a ticker has series, its code, value type, time axis mode and data table are frozen, and its
dimensions can only be appended, with a default that every series takes. Data tables have no
foreign key to `series`, so whatever deletes series here deletes their points too.

Ticker changes serialize on a lock per ticker (`TickerStore.lock`), taken by code, so that a
ticker can be locked before it exists. A transaction that changes several tickers locks them in
the order of their codes before anything else it does to them. Reads take no lock.
"""

from __future__ import annotations

import dataclasses
from collections import defaultdict
from collections.abc import Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, cast

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from combupy.conf import SettingsError
from combupy.models import EntityType
from combupy.periods import InstantLike, instant
from combupy.registry import Registry, current
from combupy.schema.tables import BIGINT, is_id
from combupy.text import listed
from combupy.timeseries.data_tables import DataTables
from combupy.timeseries.definitions import (
    Dimension,
    EntityDimension,
    RefusedError,
    Ticker,
    TickerError,
    TimeAxisMode,
    ValueDimension,
    ValueType,
    change_problems,
    dimensions_named,
    entity_problem,
    entity_value,
    problems,
    text_value,
)
from combupy.timeseries.tables import data_table, named_entity


def create_ticker(ticker: Ticker) -> Ticker:
    """Create `ticker`, and return its definition as the database holds it.

    The first ticker that names a data table creates it. Raises `TickerError` with every problem,
    creating nothing, if the definition is wrong, if a ticker has the code already, or if the data
    table exists and holds another kind of point.
    """
    with transaction() as store:
        return store.create(ticker)


def get_ticker(code: str) -> Ticker:
    """The definition of the ticker `code`. Raises `LookupError` if there is none."""
    with transaction() as store:
        return store.get(code)


def tickers(*, after: str | None = None, limit: int | None = None) -> list[Ticker]:
    """The definitions of every ticker, ordered by code, as Python orders text (by code point).

    A page of them: `after` keeps only the tickers whose codes come after it, such as the last
    code of the page before, and `limit` reads at most that many."""
    with transaction() as store:
        return store.all(after=after, limit=limit)


def series_of(
    code: str,
    values: Mapping[str, object] | None = None,
    *,
    after: int | None = None,
    limit: int | None = None,
) -> list[Series]:
    """The series of the ticker `code`, in id order: every one, or those whose value of each
    dimension `values` names, by name, is the value it gives. An entity dimension's value may be
    an entity, an id or a key.

    A page of them: `after` keeps only the series whose ids come after it, such as the last id of
    the page before, and `limit` reads at most that many.

    Raises `LookupError` if there is no ticker `code`, and `SeriesError` if `values` names a
    dimension the ticker lacks, or gives a dimension a value it can't hold.
    """
    with transaction() as store:
        return store.series_of(code, values or {}, after=after, limit=limit)


def update_ticker(
    code: str,
    *,
    new_code: str | None = None,
    name: str | None = None,
    description: str | None = None,
    unit: str | None = None,
    value_type: ValueType | None = None,
    time_axis_mode: TimeAxisMode | None = None,
    data_table: str | None = None,
    dimensions: Sequence[Dimension] | None = None,
    defaults: Mapping[str, object] | None = None,
) -> Ticker:
    """Change the fields of the ticker `code` that are given, and return its new definition.
    `new_code` is its new code.

    The labels (name, description and unit) may change at any time. The code, value type, time
    axis mode and data table are frozen once the ticker has series. Before that, a new data table
    is created as the first ticker that names it creates it, and a data table that exists must
    hold the ticker's kind of point.

    `dimensions` may only append dimensions to the ticker's. Every existing series takes the
    default that `defaults` gives an appended dimension, by its name, which a ticker with series
    needs: see `add_dimension`.

    Raises `LookupError` if there is no ticker `code`, and `TickerError` with every problem,
    changing nothing, if a change is wrong or refused.
    """
    fields = {
        "code": new_code,
        "name": name,
        "description": description,
        "unit": unit,
        "value_type": value_type,
        "time_axis_mode": time_axis_mode,
        "data_table": data_table,
        "dimensions": dimensions,
    }
    changes = {field: value for field, value in fields.items() if value is not None}
    with transaction() as store:
        return store.update(code, changes, defaults or {})


def add_dimension(code: str, dimension: Dimension, *, default: object = None) -> Ticker:
    """Append `dimension` to the ticker `code`'s dimensions, and return its new definition.

    Every existing series of the ticker takes `default` as its value of the dimension, so a ticker
    with series needs one. An entity dimension's default may be an entity, an id or a key, and
    must be an entity of the dimension's entity type or a subtype. Queries of the ticker must then
    state an operation for the dimension too.

    Raises `LookupError` if there is no ticker `code`, and `TickerError` with every problem,
    changing nothing, if the dimension or its default is wrong.
    """
    with transaction() as store:
        return store.add_dimension(code, dimension, default=default)


def delete_ticker(code: str, *, cascade: bool = False) -> None:
    """Delete the ticker `code`. Its data table stays.

    A ticker with series is deleted only with `cascade`, which deletes its series and their
    points too. Raises `LookupError` if there is no ticker `code`, and `TickerError` if it has
    series and `cascade` is false.
    """
    with transaction() as store:
        store.delete(code, cascade=cascade)


def delete_series(code: str, series: Mapping[str, object]) -> None:
    """Delete the series of the ticker `code` that `series` names, with its points.

    `series` gives the series' value of each of the ticker's dimensions, by name. An entity
    dimension's value may be an entity, an id or a key. Raises `LookupError` if there is no
    ticker `code` or no such series, and `SeriesError` if `series` names it wrongly.
    """
    with transaction() as store:
        store.delete_series(code, series)


def delete_points(
    code: str,
    series: Mapping[str, object],
    from_: InstantLike | None = None,
    until: InstantLike | None = None,
) -> None:
    """Delete the points of the series of the ticker `code` that `series` names whose `ref_ts`
    is from `from_` (included) until `until` (excluded). None leaves that side open. Plain dates
    and naive timestamps are local to TIME_ZONE. The series stays, even with no points left.

    `series` names the series as in `delete_series`, which raises the same errors. Raises
    `combupy.periods.PeriodError` if `from_` or `until` isn't an instant.
    """
    with transaction() as store:
        store.delete_points(code, series, from_, until)


@contextmanager
def transaction(*, snapshot: bool = False) -> Iterator[TickerStore]:
    """A ticker store on the current registry, in a transaction of its own: what the public
    functions of the time-series API each run in. In a `snapshot`, every statement sees the
    database as the first one did (PostgreSQL's REPEATABLE READ), so that reads one after another
    agree.

    Raises `SettingsError` if time series are off."""
    registry = current()
    if not registry.settings.TIMESERIES:
        raise SettingsError("time series are off: turn TIMESERIES on, then run migrate")
    with registry.engine.connect() as connection:
        if snapshot:
            connection.execution_options(isolation_level="REPEATABLE READ")
        with connection.begin():
            yield TickerStore(connection, registry)


class SeriesError(RefusedError):
    """A series is named wrongly. `problems` lists every reason, and `dimensions` each
    dimension's, by the name given."""

    refused = "the series of {ticker} is"

    def __init__(
        self, ticker: str, problems: Sequence[str], dimensions: Mapping[str, str] | None = None
    ) -> None:
        super().__init__(ticker, problems)
        self.dimensions = dict(dimensions or {})
        """The problem of each dimension named wrongly, by the name the caller gave: one the
        ticker lacks, or one given a value it can't hold."""


@dataclass(frozen=True)
class Series:
    """A series of a ticker: its id, and its value of each of the ticker's dimensions."""

    id: int
    """The series' numeric id, which never changes."""
    ticker: str
    """The code of its ticker."""
    dimensions: Mapping[str, int | str]
    """Its value of each of the ticker's dimensions, by name, in the ticker's order: an entity
    dimension's value is the entity's id, and a value dimension's its text."""


@dataclass(frozen=True)
class TickerCounts:
    """How many series a ticker has, and how many points they hold."""

    series: int
    points: int


class TickerStore:
    """The tickers and series of a registry, on a connection, inside its transaction."""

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
        if found := self.data_tables.provide(ticker.storage):
            raise TickerError(ticker.code, found)
        tables = self.tables
        ticker_id = self.connection.execute(
            sa.insert(tables.ticker)
            .values(
                code=ticker.code,
                name=ticker.name,
                description=ticker.description,
                unit=ticker.unit,
                value_type=ticker.value_type,
                time_axis_mode=ticker.time_axis_mode,
                data_table=ticker.data_table,
            )
            .returning(tables.ticker.c.id)
        ).scalar_one()
        if ticker.dimensions:
            self.connection.execute(
                sa.insert(tables.ticker_dimension).values(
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

    def all(self, *, after: str | None = None, limit: int | None = None) -> list[Ticker]:
        """See `tickers`."""
        code = sa.collate(self.tables.ticker.c.code, "C")
        return self._read(sa.true() if after is None else code > after, limit)

    def update(
        self,
        code: str,
        changes: Mapping[str, Any],
        defaults: Mapping[str, object] | None = None,
    ) -> Ticker:
        """Change the ticker `code`'s fields as `changes` gives them, by `Ticker`'s field names,
        with the `defaults` of the dimensions it appends, by name: see `update_ticker`. A new code
        is locked too, in the order of the codes."""
        for locked in sorted({code, changes.get("code", code)}):
            self.lock(locked)
        stored = self.get(code)
        changed = dataclasses.replace(stored, **changes).normalized()
        found = problems(changed, self.registry.catalog)
        has_series = self.has_series(code)
        if changed.code != code and self._find(changed.code) is not None:
            found.append(f"there is a ticker with the code {changed.code} already")
        added, refused = change_problems(stored, changed, defaults or {}, has_series=has_series)
        found.extend(refused)
        values, wrong = self._default_values(added, defaults or {})
        found.extend(wrong)
        if not found and changed.storage != stored.storage:
            found.extend(self.data_tables.provide(changed.storage))
        if found:
            raise TickerError(code, found)
        tables = self.tables
        ticker_id = self.connection.execute(
            sa.update(tables.ticker)
            .where(tables.ticker.c.code == code)
            .values({field: getattr(changed, field) for field in _TICKER_FIELDS})
            .returning(tables.ticker.c.id)
        ).scalar_one()
        if added:
            first = len(stored.dimensions) + 1
            self.connection.execute(
                sa.insert(tables.ticker_dimension).values(
                    [
                        self._dimension_row(ticker_id, position, dimension)
                        for position, dimension in enumerate(added, start=first)
                    ]
                )
            )
            if has_series:
                self._extend_series(ticker_id, first, added, values)
        return changed

    def add_dimension(self, code: str, dimension: Dimension, *, default: object = None) -> Ticker:
        """See `add_dimension`."""
        self.lock(code)
        stored = self.get(code)
        return self.update(
            code,
            {"dimensions": [*stored.dimensions, dimension]},
            {} if default is None else {dimension.name: default},
        )

    def delete(self, code: str, *, cascade: bool = False) -> None:
        """See `delete_ticker`."""
        self.lock(code)
        definition = self.get(code)
        if self.has_series(code) and not cascade:
            raise TickerError(
                code,
                [
                    "the ticker has series: delete it with cascade=True to delete them and"
                    " their points too"
                ],
            )
        series = self.tables.series
        self._delete_series(definition, series.c.ticker_id == self.tables.ticker_id(code))
        ticker = self.tables.ticker
        self.connection.execute(sa.delete(ticker).where(ticker.c.code == code))

    def delete_series(self, code: str, series: Mapping[str, object]) -> None:
        """See `delete_series`."""
        self.lock(code)
        definition = self.get(code)
        self._delete_series(
            definition, self.tables.series.c.id == self._series_id(definition, series)
        )

    def delete_points(
        self,
        code: str,
        series: Mapping[str, object],
        from_: InstantLike | None = None,
        until: InstantLike | None = None,
    ) -> None:
        """See `delete_points`."""
        self.lock(code)
        definition = self.get(code)
        series_id = self._series_id(definition, series)
        data = self._data_table(definition)
        time_zone = self.registry.settings.TIME_ZONE
        selected = [data.c.series_id == series_id]
        if from_ is not None:
            selected.append(data.c.ref_ts >= instant(from_, time_zone))
        if until is not None:
            selected.append(data.c.ref_ts < instant(until, time_zone))
        self.connection.execute(sa.delete(data).where(*selected))

    def _series_id(self, ticker: Ticker, values: Mapping[str, object]) -> int:
        """The id of the series of `ticker` that `values` names, by dimension name. Raises
        `SeriesError` if it names one wrongly, and `LookupError` if there is none."""
        names = [dimension.name for dimension in ticker.dimensions]
        elements = self._stored_values(ticker, values, every=True)
        series = self.tables.series
        series_id = self.connection.execute(
            sa.select(series.c.id).where(
                series.c.ticker_id == self.tables.ticker_id(ticker.code),
                series.c.dimension_values
                == sa.cast(postgresql.array(list(elements.values())), postgresql.ARRAY(sa.Text)),
            )
        ).scalar_one_or_none()
        if series_id is None:
            given = [f"{name} {_shown(values[name])}" for name in names]
            raise LookupError(
                f"there is no series of {ticker.code}" + (f" with {listed(given)}" if given else "")
            )
        return int(series_id)

    def series_of(
        self,
        code: str,
        values: Mapping[str, object],
        *,
        after: int | None = None,
        limit: int | None = None,
    ) -> list[Series]:
        """See `series_of`."""
        definition = self.get(code)
        names = [dimension.name for dimension in definition.dimensions]
        elements = self._stored_values(definition, values)
        series = self.tables.series
        selected = [series.c.ticker_id == self.tables.ticker_id(code)]
        selected += [
            series.c.dimension_values[names.index(name) + 1] == element
            for name, element in elements.items()
        ]
        if after is not None:
            selected.append(series.c.id > max(min(after, BIGINT[-1]), BIGINT[0]))
        rows = self.connection.execute(
            sa.select(series.c.id, series.c.dimension_values)
            .where(*selected)
            .order_by(series.c.id)
            .limit(limit)
        )
        return [_series(definition, row.id, row.dimension_values) for row in rows]

    def get_series(self, series_id: int) -> Series:
        """The series whose id is `series_id`. Raises `LookupError` if there is none."""
        series, ticker = self.tables.series, self.tables.ticker
        row = self.connection.execute(
            sa.select(ticker.c.code, series.c.dimension_values)
            .join_from(series, ticker)
            .where(is_id(series.c.id, series_id))
        ).one_or_none()
        if row is None:
            raise LookupError(f"there is no series {series_id}")
        return _series(self.get(row.code), series_id, row.dimension_values)

    def _stored_values(
        self, ticker: Ticker, values: Mapping[str, object], *, every: bool = False
    ) -> dict[str, sa.ColumnElement[str]]:
        """The values that `values` gives the dimensions of `ticker` it names, by name, as
        `series.dimension_values` holds them (an entity's id as text, which is NULL for an entity
        the registry lacks), in the ticker's order. Raises `SeriesError` if `values` names a
        dimension the ticker lacks, or gives one a value it can't hold, or, with `every`, leaves
        one out."""
        names = [dimension.name for dimension in ticker.dimensions]
        found = []
        by_dimension: dict[str, str] = {}
        if every and (missing := [name for name in names if name not in values]):
            verb = "is" if len(missing) == 1 else "are"
            found.append(f"the {dimensions_named(missing)} {verb} missing")
        if unknown := [str(name) for name in values if name not in names]:
            found.append(f"{ticker.code} has no {dimensions_named(unknown)}")
            by_dimension |= {name: f"{ticker.code} has no dimension {name}" for name in unknown}
        entity = self.registry.tables.entity
        elements: dict[str, sa.ColumnElement[str]] = {}
        for dimension in ticker.dimensions:
            if dimension.name not in values:
                continue
            value = values[dimension.name]
            try:
                if isinstance(dimension, EntityDimension):
                    named = _entity_named(entity, *entity_value(value))
                    elements[dimension.name] = (
                        sa.select(sa.cast(entity.c.id, sa.Text)).where(named).scalar_subquery()
                    )
                else:
                    elements[dimension.name] = sa.literal(text_value(value), sa.Text)
            except ValueError as error:
                found.append(f"{dimension.name}: {error}")
                by_dimension[dimension.name] = str(error)
        if found:
            raise SeriesError(ticker.code, found, by_dimension)
        return elements

    def _delete_series(self, ticker: Ticker, selected: sa.ColumnElement[bool]) -> None:
        """Delete the series of `ticker` that meet `selected`, and their points.

        Data tables have no foreign key to `series`, so the points go first, by hand."""
        series = self.tables.series
        ids = sa.select(series.c.id).where(selected)
        data = self._data_table(ticker)
        self.connection.execute(sa.delete(data).where(data.c.series_id.in_(ids)))
        self.connection.execute(sa.delete(series).where(selected))

    def _data_table(self, ticker: Ticker) -> sa.Table:
        """The data table of `ticker`'s points."""
        return data_table(self.tables.schema, ticker.storage)

    def _default_values(
        self, added: Sequence[Dimension], defaults: Mapping[str, object]
    ) -> tuple[dict[str, str], list[str]]:
        """The defaults of the `added` dimensions, by name, as `series.dimension_values` holds
        them, and what is wrong with them. A default is checked like any value of its dimension
        (`change_problems` says which defaults a ticker with series needs)."""
        values: dict[str, str] = {}
        found: list[str] = []
        for dimension in added:
            name = dimension.name
            if name not in defaults:
                continue
            if (
                isinstance(dimension, EntityDimension)
                and dimension.entity_type_code not in self.registry.catalog.entity_types
            ):
                continue  # The definition's problems say so.
            try:
                if isinstance(dimension, EntityDimension):
                    entity_id, key = entity_value(defaults[name])
                else:
                    values[name] = text_value(defaults[name])
                    continue
            except ValueError as error:
                found.append(f"{name}: {error}")
                continue
            given = sa.select(
                sa.literal(entity_id, sa.BigInteger).label("id"),
                sa.literal(key, sa.Text).label("key"),
            )
            wrong = self.entity_problems(dimension, cast("sa.Select[Any]", given))
            if wrong:
                found.extend(wrong)
                continue
            entity = self.registry.tables.entity
            values[name] = str(
                self.connection.execute(
                    sa.select(entity.c.id).where(_entity_named(entity, entity_id, key))
                ).scalar_one()
            )
        names = {dimension.name for dimension in added}
        if unknown := [name for name in defaults if name not in names]:
            found.append(
                f"{listed(unknown)} name no new dimension, so they take no default"
                if len(unknown) > 1
                else f"{unknown[0]} names no new dimension, so it takes no default"
            )
        return values, found

    def _extend_series(
        self,
        ticker_id: int,
        first: int,
        added: Sequence[Dimension],
        values: Mapping[str, str],
    ) -> None:
        """Give every series of the ticker `ticker_id` the default of each of the `added`
        dimensions, the first of which is at the position `first`."""
        series = self.tables.series
        defaults = sa.cast(
            postgresql.array([values[dimension.name] for dimension in added]),
            postgresql.ARRAY(sa.Text),
        )
        self.connection.execute(
            sa.update(series)
            .where(series.c.ticker_id == ticker_id)
            .values(dimension_values=series.c.dimension_values.op("||")(defaults))
        )
        for position, dimension in enumerate(added, start=first):
            if isinstance(dimension, EntityDimension):
                self.connection.execute(
                    sa.insert(self.tables.series_entity).from_select(
                        ["series_id", "position", "entity_id"],
                        sa.select(
                            series.c.id,
                            sa.literal(position, sa.SmallInteger),
                            sa.literal(int(values[dimension.name]), sa.BigInteger),
                        ).where(series.c.ticker_id == ticker_id),
                    )
                )

    def entity_problems(self, dimension: EntityDimension, given: sa.Select[Any]) -> list[str]:
        """Why the entities that `given` names can't be values of `dimension`: entities that
        don't exist, or that are of a type the dimension doesn't hold.

        `given` returns two columns, `id` and `key`, of which one names an entity in each row, as
        `entity_value` gives them.
        """
        tables = self.registry.tables
        entity, entity_type = tables.entity, tables.entity_type
        named = given.subquery("given")
        rows = self.connection.execute(
            sa.select(named.c.id, named.c.key, entity.c.key.label("found"), entity_type.c.code)
            .select_from(
                named.outerjoin(
                    entity, sa.or_(entity.c.id == named.c.id, entity.c.key == named.c.key)
                ).outerjoin(entity_type, entity_type.c.id == entity.c.type_id)
            )
            .where(
                sa.or_(
                    entity.c.id.is_(None),
                    entity_type.c.code.not_in(
                        self.registry.catalog.subtypes(dimension.entity_type_code)
                    ),
                )
            )
            .order_by(named.c.id, sa.collate(named.c.key, "C"))
        )
        found = []
        for row in rows:
            if row.found is not None:
                shown = row.found
            else:
                shown = f"with the id {row.id}" if row.key is None else row.key
            if problem := entity_problem(dimension, shown, row.code, self.registry.catalog):
                found.append(f"{dimension.name}: {problem}")
        return found

    def known_entities(self, values: Collection[int | str]) -> set[int | str]:
        """The ids and keys among `values` that name an entity of the registry."""
        entity = self.registry.tables.entity
        found = self.connection.execute(
            sa.select(entity.c.id, entity.c.key).where(named_entity(entity, values))
        )
        return {value for row in found for value in row} & set(values)

    def counts(self, code: str) -> TickerCounts:
        """How many series the ticker `code` has, and how many points they hold: what deleting
        it with the cascade deletes. Raises `LookupError` if there is no ticker `code`."""
        definition = self.get(code)
        series = self.tables.series
        data = self._data_table(definition)
        counted = self.connection.execute(
            sa.select(
                sa.select(sa.func.count())
                .select_from(series)
                .where(series.c.ticker_id == self.tables.ticker_id(code))
                .scalar_subquery(),
                sa.select(sa.func.count())
                .select_from(data.join(series, data.c.series_id == series.c.id))
                .where(series.c.ticker_id == self.tables.ticker_id(code))
                .scalar_subquery(),
            )
        ).one()
        return TickerCounts(series=counted[0], points=counted[1])

    def tickers_using(self, keys: Collection[str]) -> dict[str, list[str]]:
        """The codes of the tickers whose series use each of the entities `keys`, by key, in
        order. An entity that no series uses is left out.

        One statement reads them all, with the keys as one array, so that a sync that removes
        many entities stays within PostgreSQL's limit on parameters.
        """
        tables = self.tables
        entity = self.registry.tables.entity
        array = sa.bindparam("keys", sorted(set(keys)), type_=postgresql.ARRAY(sa.Text))
        rows = self.connection.execute(
            sa.select(entity.c.key, tables.ticker.c.code)
            .distinct()
            .select_from(
                entity.join(tables.series_entity, tables.series_entity.c.entity_id == entity.c.id)
                .join(tables.series)
                .join(tables.ticker)
            )
            .where(entity.c.key == sa.any_(array))
        )
        tickers: dict[str, list[str]] = {}
        for key, code in rows:
            tickers.setdefault(key, []).append(code)
        return {key: sorted(codes) for key, codes in sorted(tickers.items())}

    def has_series(self, code: str) -> bool:
        """Whether the ticker `code` has series."""
        series = self.tables.series
        return bool(
            self.connection.execute(
                sa.select(sa.exists().where(series.c.ticker_id == self.tables.ticker_id(code)))
            ).scalar_one()
        )

    def _find(self, code: str) -> Ticker | None:
        return next(iter(self._read(self.tables.ticker.c.code == code)), None)

    def _read(self, selected: sa.ColumnElement[bool], limit: int | None = None) -> list[Ticker]:
        """The definitions of the first `limit` tickers (every one, for None) that meet
        `selected`, ordered by code point, as Python orders text."""
        ticker, dimension = self.tables.ticker, self.tables.ticker_dimension
        entity_type = self.registry.tables.entity_type
        rows = self.connection.execute(
            sa.select(ticker).where(selected).order_by(sa.collate(ticker.c.code, "C")).limit(limit)
        ).all()
        dimensions: defaultdict[int, list[Dimension]] = defaultdict(list)
        for row in self.connection.execute(
            sa.select(dimension.c.ticker_id, dimension.c.name, entity_type.c.code)
            .select_from(
                dimension.outerjoin(entity_type, dimension.c.entity_type_id == entity_type.c.id)
            )
            .where(dimension.c.ticker_id.in_([row.id for row in rows]))
            .order_by(dimension.c.ticker_id, dimension.c.position)
        ):
            dimensions[row.ticker_id].append(
                ValueDimension(row.name)
                if row.code is None
                else EntityDimension(row.name, row.code)
            )
        return [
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

    def _dimension_row(
        self, ticker_id: int, position: int, dimension: Dimension
    ) -> dict[str, object]:
        row: dict[str, object] = {
            "ticker_id": ticker_id,
            "position": position,
            "name": dimension.name,
            "kind": dimension.kind,
            "entity_type_id": None,
        }
        if isinstance(dimension, EntityDimension):
            entity_type = self.registry.tables.entity_type
            row["entity_type_id"] = (
                sa.select(entity_type.c.id)
                .where(entity_type.c.code == dimension.entity_type_code)
                .scalar_subquery()
            )
        return row


_TICKER_FIELDS = (
    "code",
    "name",
    "description",
    "unit",
    "value_type",
    "time_axis_mode",
    "data_table",
)
"""The fields of a ticker that its row in the `ticker` table holds."""


def _entity_named(
    entity: sa.Table, entity_id: int | None, key: str | None
) -> sa.ColumnElement[bool]:
    """Whether a row of `entity` is the entity with the id `entity_id`, or else the key `key`, as
    `entity_value` gives them. An id beyond those the database holds names none."""
    if entity_id is None:
        return entity.c.key == key
    return is_id(entity.c.id, entity_id)


def _series(ticker: Ticker, series_id: int, stored: Sequence[str]) -> Series:
    """The series `series_id` of `ticker`, from its `dimension_values` as the series table holds
    them: an entity's id as text."""
    return Series(
        series_id,
        ticker.code,
        {
            dimension.name: int(value) if isinstance(dimension, EntityDimension) else value
            for dimension, value in zip(ticker.dimensions, stored, strict=True)
        },
    )


def _shown(value: object) -> str:
    """A dimension's value, as a message shows it: an entity by its key."""
    return value.key if isinstance(value, EntityType) else str(value)
