"""The ticker store: the tickers, with their dimensions, and their series, as the database holds
them.

`create_ticker`, `get_ticker`, `tickers`, `update_ticker`, `add_dimension`, `delete_ticker`,
`delete_series` and `delete_points` each run in a transaction of their own. `TickerStore` does
the same on a connection that the caller's transaction owns, so that one transaction can change
several tickers, or change tickers and write points.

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
from combupy.text import listed
from combupy.timeseries.data_tables import DataTables
from combupy.timeseries.definitions import (
    Dimension,
    EntityDimension,
    Ticker,
    TickerError,
    TimeAxisMode,
    ValueDimension,
    ValueType,
    dimension_changes,
    entity_value,
    frozen_problems,
    problems,
    text_value,
)
from combupy.timeseries.tables import data_table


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


def tickers() -> list[Ticker]:
    """The definitions of every ticker, ordered by code."""
    with transaction() as store:
        return store.all()


def update_ticker(
    ticker: str,
    *,
    code: str | None = None,
    name: str | None = None,
    description: str | None = None,
    unit: str | None = None,
    value_type: ValueType | None = None,
    time_axis_mode: TimeAxisMode | None = None,
    data_table: str | None = None,
    dimensions: Sequence[Dimension] | None = None,
    defaults: Mapping[str, object] | None = None,
) -> Ticker:
    """Change the fields of the ticker `ticker` that are given, and return its new definition.

    The labels (name, description and unit) may change at any time. The code, value type, time
    axis mode and data table are frozen once the ticker has series. Before that, a new data table
    is created as the first ticker that names it creates it, and a data table that exists must
    hold the ticker's kind of point.

    `dimensions` may only append dimensions to the ticker's. Every existing series takes the
    default that `defaults` gives an appended dimension, by its name, which a ticker with series
    needs: see `add_dimension`.

    Raises `LookupError` if there is no ticker `ticker`, and `TickerError` with every problem,
    changing nothing, if a change is wrong or refused.
    """
    with transaction() as store:
        return store.update(
            ticker,
            code=code,
            name=name,
            description=description,
            unit=unit,
            value_type=value_type,
            time_axis_mode=time_axis_mode,
            data_table=data_table,
            dimensions=dimensions,
            defaults=defaults,
        )


def add_dimension(ticker: str, dimension: Dimension, *, default: object = None) -> Ticker:
    """Append `dimension` to the ticker `ticker`'s dimensions, and return its new definition.

    Every existing series of the ticker takes `default` as its value of the dimension, so a ticker
    with series needs one. An entity dimension's default may be an entity, an id or a key, and
    must be an entity of the dimension's entity type or a subtype. Queries of the ticker must then
    state an operation for the dimension too.

    Raises `LookupError` if there is no ticker `ticker`, and `TickerError` with every problem,
    changing nothing, if the dimension or its default is wrong.
    """
    with transaction() as store:
        return store.add_dimension(ticker, dimension, default=default)


def delete_ticker(ticker: str, *, cascade: bool = False) -> None:
    """Delete the ticker `ticker`. Its data table stays.

    A ticker with series is deleted only with `cascade`, which deletes its series and their
    points too. Raises `LookupError` if there is no ticker `ticker`, and `TickerError` if it has
    series and `cascade` is false.
    """
    with transaction() as store:
        store.delete(ticker, cascade=cascade)


def delete_series(ticker: str, series: Mapping[str, object]) -> None:
    """Delete the series of the ticker `ticker` that `series` names, with its points.

    `series` gives the series' value of each of the ticker's dimensions, by name. An entity
    dimension's value may be an entity, an id or a key. Raises `LookupError` if there is no
    ticker `ticker` or no such series, and `SeriesError` if `series` names it wrongly.
    """
    with transaction() as store:
        store.delete_series(ticker, series)


def delete_points(
    ticker: str,
    series: Mapping[str, object],
    from_: InstantLike | None = None,
    until: InstantLike | None = None,
) -> None:
    """Delete the points of the series of the ticker `ticker` that `series` names whose `ref_ts`
    is from `from_` (included) until `until` (excluded). None leaves that side open. Plain dates
    and naive timestamps are local to TIME_ZONE. The series stays, even with no points left.

    `series` names the series as in `delete_series`, which raises the same errors. Raises
    `combupy.periods.PeriodError` if `from_` or `until` isn't an instant.
    """
    with transaction() as store:
        store.delete_points(ticker, series, from_, until)


@contextmanager
def transaction() -> Iterator[TickerStore]:
    """A ticker store on the current registry, in a transaction of its own: what the public
    functions of the time-series API each run in.

    Raises `SettingsError` if time series are off."""
    registry = current()
    if not registry.settings.TIMESERIES:
        raise SettingsError("time series are off: turn TIMESERIES on, then run migrate")
    with registry.engine.begin() as connection:
        yield TickerStore(connection, registry)


class SeriesError(ValueError):
    """A series is named wrongly. `problems` lists every reason."""

    def __init__(self, ticker: str, problems: Sequence[str]) -> None:
        self.ticker = ticker
        self.problems = list(problems)
        super().__init__(
            f"the series of {ticker} is refused:" + "".join(f"\n  {p}" for p in problems)
        )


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
        ticker: str,
        *,
        code: str | None = None,
        name: str | None = None,
        description: str | None = None,
        unit: str | None = None,
        value_type: ValueType | None = None,
        time_axis_mode: TimeAxisMode | None = None,
        data_table: str | None = None,
        dimensions: Sequence[Dimension] | None = None,
        defaults: Mapping[str, object] | None = None,
    ) -> Ticker:
        """See `update_ticker`. A new code is locked too, in the order of the codes."""
        for locked in sorted({ticker, code or ticker}):
            self.lock(locked)
        stored = self.get(ticker)
        fields = {
            "code": code,
            "name": name,
            "description": description,
            "unit": unit,
            "value_type": value_type,
            "time_axis_mode": time_axis_mode,
            "data_table": data_table,
        }
        given: dict[str, Any] = {
            field: value for field, value in fields.items() if value is not None
        }
        if dimensions is not None:
            given["dimensions"] = dimensions
        changed = dataclasses.replace(stored, **given).normalized()
        found = problems(changed, self.registry.catalog)
        has_series = self._has_series(ticker)
        if has_series:
            found.extend(frozen_problems(stored, changed))
        if changed.code != ticker and self._find(changed.code) is not None:
            found.append(f"there is a ticker with the code {changed.code} already")
        added, refused = dimension_changes(stored.dimensions, changed.dimensions)
        found.extend(refused)
        values, wrong = self._default_values(added, defaults or {}, has_series)
        found.extend(wrong)
        if not found and changed.storage != stored.storage:
            found.extend(self.data_tables.provide(changed.storage))
        if found:
            raise TickerError(ticker, found)
        t = self.tables
        ticker_id = self.connection.execute(
            sa.update(t.ticker)
            .where(t.ticker.c.code == ticker)
            .values({field: getattr(changed, field) for field in fields})
            .returning(t.ticker.c.id)
        ).scalar_one()
        if added:
            first = len(stored.dimensions) + 1
            self.connection.execute(
                sa.insert(t.ticker_dimension).values(
                    [
                        self._dimension_row(ticker_id, position, dimension)
                        for position, dimension in enumerate(added, start=first)
                    ]
                )
            )
            if has_series:
                self._extend_series(ticker_id, first, added, values)
        return changed

    def add_dimension(self, ticker: str, dimension: Dimension, *, default: object = None) -> Ticker:
        """See `add_dimension`."""
        self.lock(ticker)
        stored = self.get(ticker)
        return self.update(
            ticker,
            dimensions=[*stored.dimensions, dimension],
            defaults={} if default is None else {dimension.name: default},
        )

    def delete(self, ticker: str, *, cascade: bool = False) -> None:
        """See `delete_ticker`."""
        self.lock(ticker)
        definition = self.get(ticker)
        if self._has_series(ticker) and not cascade:
            raise TickerError(
                ticker,
                [
                    "the ticker has series: delete it with cascade=True to delete them and"
                    " their points too"
                ],
            )
        series = self.tables.series
        self._delete_series(definition, series.c.ticker_id == self.tables.ticker_id(ticker))
        t = self.tables.ticker
        self.connection.execute(sa.delete(t).where(t.c.code == ticker))

    def delete_series(self, ticker: str, series: Mapping[str, object]) -> None:
        """See `delete_series`."""
        self.lock(ticker)
        definition = self.get(ticker)
        self._delete_series(
            definition, self.tables.series.c.id == self._series_id(definition, series)
        )

    def delete_points(
        self,
        ticker: str,
        series: Mapping[str, object],
        from_: InstantLike | None = None,
        until: InstantLike | None = None,
    ) -> None:
        """See `delete_points`."""
        self.lock(ticker)
        definition = self.get(ticker)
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
        found = []
        if missing := [name for name in names if name not in values]:
            verb = "is" if len(missing) == 1 else "are"
            found.append(f"the {_dimensions(missing)} {verb} missing")
        if unknown := [str(name) for name in values if name not in names]:
            found.append(f"{ticker.code} has no {_dimensions(unknown)}")
        entity = self.registry.tables.entity
        elements: list[sa.ColumnElement[str]] = []
        for dimension in ticker.dimensions:
            if dimension.name not in values:
                continue
            value = values[dimension.name]
            try:
                if isinstance(dimension, EntityDimension):
                    named = _entity_named(entity, *entity_value(value))
                    elements.append(
                        sa.select(sa.cast(entity.c.id, sa.Text)).where(named).scalar_subquery()
                    )
                else:
                    elements.append(sa.literal(text_value(value), sa.Text))
            except ValueError as error:
                found.append(f"{dimension.name}: {error}")
        if found:
            raise SeriesError(ticker.code, found)
        series = self.tables.series
        series_id = self.connection.execute(
            sa.select(series.c.id).where(
                series.c.ticker_id == self.tables.ticker_id(ticker.code),
                series.c.dimension_values
                == sa.cast(postgresql.array(elements), postgresql.ARRAY(sa.Text)),
            )
        ).scalar_one_or_none()
        if series_id is None:
            given = [f"{name} {_shown(values[name])}" for name in names]
            raise LookupError(
                f"there is no series of {ticker.code}" + (f" with {listed(given)}" if given else "")
            )
        return int(series_id)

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
        self, added: Sequence[Dimension], defaults: Mapping[str, object], has_series: bool
    ) -> tuple[dict[str, str], list[str]]:
        """The defaults of the `added` dimensions, by name, as `series.dimension_values` holds
        them, and what is wrong with them. A default is checked like any value of its dimension,
        and a ticker with series needs one for each added dimension."""
        values: dict[str, str] = {}
        found: list[str] = []
        for dimension in added:
            name = dimension.name
            if name not in defaults:
                if has_series:
                    found.append(
                        f"the ticker has series, so the new dimension {name} needs a default"
                    )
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
            if row.found is None:
                entity_named = f"with the id {row.id}" if row.key is None else row.key
                found.append(f"{dimension.name}: there is no entity {entity_named}")
            else:
                found.append(
                    f"{dimension.name}: {row.found} is a {row.code}, not a"
                    f" {dimension.entity_type_code}"
                )
        return found

    def counts(self, ticker: str) -> TickerCounts:
        """How many series the ticker `ticker` has, and how many points they hold: what
        deleting it with the cascade deletes. Raises `LookupError` if there is no ticker
        `ticker`."""
        definition = self.get(ticker)
        series = self.tables.series
        data = self._data_table(definition)
        counted = self.connection.execute(
            sa.select(
                sa.select(sa.func.count())
                .select_from(series)
                .where(series.c.ticker_id == self.tables.ticker_id(ticker))
                .scalar_subquery(),
                sa.select(sa.func.count())
                .select_from(data.join(series, data.c.series_id == series.c.id))
                .where(series.c.ticker_id == self.tables.ticker_id(ticker))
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
        t = self.tables
        entity = self.registry.tables.entity
        array = sa.bindparam("keys", sorted(set(keys)), type_=postgresql.ARRAY(sa.Text))
        rows = self.connection.execute(
            sa.select(entity.c.key, t.ticker.c.code)
            .distinct()
            .select_from(
                entity.join(t.series_entity, t.series_entity.c.entity_id == entity.c.id)
                .join(t.series)
                .join(t.ticker)
            )
            .where(entity.c.key == sa.any_(array))
        )
        tickers: dict[str, list[str]] = {}
        for key, code in rows:
            tickers.setdefault(key, []).append(code)
        return {key: sorted(codes) for key, codes in sorted(tickers.items())}

    def has_series(self, ticker: str) -> bool:
        """Whether the ticker `ticker` has series."""
        return self._has_series(ticker)

    def _has_series(self, code: str) -> bool:
        """Whether the ticker `code` has series."""
        series = self.tables.series
        return bool(
            self.connection.execute(
                sa.select(sa.exists().where(series.c.ticker_id == self.tables.ticker_id(code)))
            ).scalar_one()
        )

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


def _entity_named(
    entity: sa.Table, entity_id: int | None, key: str | None
) -> sa.ColumnElement[bool]:
    """Whether a row of `entity` is the entity with the id `entity_id`, or else the key `key`, as
    `entity_value` gives them."""
    return entity.c.id == entity_id if entity_id is not None else entity.c.key == key


def _dimensions(names: Sequence[str]) -> str:
    """`the dimension a`, or `the dimensions a and b`, without `the`."""
    return f"dimension {names[0]}" if len(names) == 1 else f"dimensions {listed(names)}"


def _shown(value: object) -> str:
    """A dimension's value, as a message shows it: an entity by its key."""
    return value.key if isinstance(value, EntityType) else str(value)
