"""The point writer: a ticker's points, written in bulk, in one transaction per call.

`write_points(ticker, rows)` takes rows, or a pandas or a polars DataFrame, in long format: one
column per dimension, then `ref_ts`, `issue_ts` on a double-axis ticker, and `value`. In one
transaction, it:

1. reads each row into the staging table's values (`Staging.records`), and loads them into the
   staging table, a temporary table, through COPY;
2. checks each entity dimension's values once, whether given as an entity, an id or a key: the
   entity exists, and is of the dimension's entity type or a subtype;
3. registers the series that don't exist yet;
4. upserts the points into the ticker's data table: a point that exists takes the new value.

Each issue of a `ref_ts` on a double-axis ticker is a point of its own. A value of None is stored
as NULL, a point known to be missing. A naive `ref_ts` or `issue_ts` is local to TIME_ZONE.
Points are not compared to the lifetimes of their entities. When one call writes a point more
than once, the last row wins. Anything wrong refuses the whole call with `PointError`, and writes
nothing.

Writers take their ticker's lock shared: they write alongside each other, while a change to the
ticker waits for them, and they for it.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, cast

import psycopg
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from combupy.models import EntityType
from combupy.periods import PeriodError, instant
from combupy.registry import Registry
from combupy.text import listed
from combupy.timeseries import frames
from combupy.timeseries.catalog import TickerCatalog, transaction
from combupy.timeseries.definitions import EntityDimension, Ticker, ValueType
from combupy.timeseries.tables import TIMESTAMP, VALUE_COLUMN_TYPES, data_table

type Column = sa.ColumnElement[Any]

type Row = Mapping[str, object]
"""A row of points in long format: a value for each of the ticker's columns, by name."""

type Points = Iterable[Row] | frames.DataFrame
"""Points in long format: rows, or a pandas or a polars DataFrame with a column per column of
the ticker."""


class PointError(ValueError):
    """A write of points is refused. `problems` lists the reasons."""

    def __init__(self, ticker: str, problems: Sequence[str]) -> None:
        self.ticker = ticker
        self.problems = list(problems)
        super().__init__(
            f"the points of {ticker} are refused:" + "".join(f"\n  {p}" for p in problems)
        )


def write_points(ticker: str, rows: Points) -> None:
    """Write the points of the ticker `ticker` that `rows` hold, in long format: one column per
    dimension, then `ref_ts`, `issue_ts` if the ticker has a double axis, and `value`. `rows` are
    mappings of column names to values, or a pandas or a polars DataFrame, whose missing values
    (NaN, NaT, NA or null) are None.

    An entity dimension's value may be an entity, its id or its key. A point that exists takes
    the new value. Raises `LookupError` if there is no ticker `ticker`, and `PointError`, writing
    nothing, if a row or an entity is wrong.
    """
    with transaction() as catalog:
        PointWriter(catalog).write(ticker, rows)


class PointWriter:
    """Writes points on the connection of a time-series catalog, inside its transaction."""

    def __init__(self, catalog: TickerCatalog) -> None:
        self.catalog = catalog
        self.connection = catalog.connection
        self.registry = catalog.registry

    def write(self, code: str, rows: Points) -> None:
        """See `write_points`."""
        self.catalog.lock(code, shared=True)
        ticker = self.catalog.get(code)
        staging = Staging(ticker, self.registry.settings.TIME_ZONE)
        staging.table.create(self.connection)
        problems = self._load(staging, rows) or self._entity_problems(staging)
        if not problems:
            self._register_series(staging)
            self._upsert(staging)
        staging.table.drop(self.connection)  # So that the transaction can write again.
        if problems:
            raise PointError(code, problems)

    def _load(self, staging: Staging, rows: Points) -> list[str]:
        """Copy `rows` into the staging table, up to the first wrong one. Returns what is wrong
        with it, if anything."""
        table = staging.table
        columns = ", ".join(column.name for column in table.columns)
        raw = cast(psycopg.Connection[Any], self.connection.connection.driver_connection)
        statement = f"COPY {table.name} ({columns}) FROM STDIN (FORMAT BINARY)"
        with raw.cursor() as cursor, cursor.copy(statement) as copy:
            copy.set_types(staging.copy_types)
            try:
                for record in staging.records(rows):
                    copy.write_row(record)
            except RowError as error:
                return error.problems
        return []

    def _entity_problems(self, staging: Staging) -> list[str]:
        """Why entity dimensions' values are wrong, if they are."""
        found = []
        for position, dimension in staging.entity_dimensions():
            ids, keys = staging.entity_columns(position)
            given = sa.select(ids.label("id"), keys.label("key")).distinct()
            found.extend(entity_problems(self.connection, self.registry, dimension, given))
        return found

    def _register_series(self, staging: Staging) -> None:
        """Register the series of the staged points that don't exist yet."""
        tables = self.registry.timeseries_tables
        series = tables.series
        source, dimension_values = staging.series_values(self.registry.tables.entity)
        new = (
            postgresql.insert(series)
            .from_select(
                ["ticker_id", "dimension_values"],
                sa.select(self._ticker_id(staging.ticker), dimension_values)
                .select_from(source)
                .distinct(),
            )
            .on_conflict_do_nothing(index_elements=["ticker_id", "dimension_values"])
            .returning(series.c.id, series.c.dimension_values)
        )
        positions = [position for position, _ in staging.entity_dimensions()]
        if not positions:
            self.connection.execute(new)
            return
        created = new.cte("created")
        self.connection.execute(
            sa.insert(tables.series_entity).from_select(
                ["series_id", "position", "entity_id"],
                sa.union_all(
                    *(
                        sa.select(
                            created.c.id,
                            sa.literal(position, sa.SmallInteger),
                            sa.cast(created.c.dimension_values[position], sa.BigInteger),
                        )
                        for position in positions
                    )
                ),
            )
        )

    def _upsert(self, staging: Staging) -> None:
        """Write the staged points into the data table: the last of each point's rows."""
        ticker = staging.ticker
        series = self.registry.timeseries_tables.series
        data = data_table(
            self.registry.settings.TIMESERIES_SCHEMA,
            ticker.data_table,
            ticker.value_type,
            ticker.time_axis_mode,
        )
        source, dimension_values = staging.series_values(self.registry.tables.entity)
        staged = staging.table.c
        key = [
            series.c.id,
            *(staged[column.name] for column in data.primary_key if column.name != "series_id"),
        ]
        points = (
            sa.select(*key, staged.value)
            .select_from(
                source.join(
                    series,
                    sa.and_(
                        series.c.ticker_id == self._ticker_id(ticker),
                        series.c.dimension_values == dimension_values,
                    ),
                )
            )
            .ext(postgresql.distinct_on(*key))
            .order_by(*key, staged.line.desc())
        )
        upsert = postgresql.insert(data).from_select(
            [column.name for column in data.primary_key] + ["value"], points
        )
        self.connection.execute(
            upsert.on_conflict_do_update(
                index_elements=list(data.primary_key), set_={"value": upsert.excluded.value}
            )
        )

    def _ticker_id(self, ticker: Ticker) -> sa.ScalarSelect[int]:
        t = self.registry.timeseries_tables.ticker
        return sa.select(t.c.id).where(t.c.code == ticker.code).scalar_subquery()


def entity_problems(
    connection: sa.Connection,
    registry: Registry,
    dimension: EntityDimension,
    given: sa.Select[Any],
) -> list[str]:
    """Why the entities that `given` names can't be values of `dimension`: entities that don't
    exist, or that are of a type the dimension doesn't hold.

    `given` returns two columns, `id` and `key`, of which one names an entity in each row, as
    `entity_value` gives them.
    """
    entity, entity_type = registry.tables.entity, registry.tables.entity_type
    named = given.subquery("given")
    rows = connection.execute(
        sa.select(named.c.id, named.c.key, entity.c.key.label("found"), entity_type.c.code)
        .select_from(
            named.outerjoin(
                entity, sa.or_(entity.c.id == named.c.id, entity.c.key == named.c.key)
            ).outerjoin(entity_type, entity_type.c.id == entity.c.type_id)
        )
        .where(
            sa.or_(
                entity.c.id.is_(None),
                entity_type.c.code.not_in(registry.catalog.subtypes(dimension.entity_type_code)),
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
                f"{dimension.name}: {row.found} is a {row.code}, not a {dimension.entity_type_code}"
            )
    return found


class RowError(ValueError):
    """A row can't be written. `problems` says why, naming the row."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = list(problems)
        super().__init__("\n".join(problems))


class _Refused(ValueError):
    """A value can't be written in its column."""


@dataclass(frozen=True)
class _Column:
    """One of a ticker's columns: how its values go into the staging table."""

    name: str
    staged: Sequence[sa.Column[Any]]
    """The staging table's columns that hold its values."""
    copy_types: Sequence[str]
    """Their types, as COPY names them."""
    stage: Callable[[object], Sequence[object]]
    """The staged values of a value in the column. Raises `_Refused`."""


_COPY_TYPES: dict[ValueType, str] = {
    "float": "float8",
    "int": "int8",
    "numeric": "numeric",
    "bool": "bool",
    "text": "text",
}


class Staging:
    """The staging table of one write of a ticker's points, and how rows become its records.

    It has a column `line` (the row's number, from 1), then, for each dimension in order, two
    columns for an entity dimension (`d<position>_id` and `d<position>_key`, of which one holds
    the value given), or one (`d<position>`) for a value dimension, then `ref_ts`, `issue_ts` on
    a double axis, and `value`.
    """

    def __init__(self, ticker: Ticker, time_zone: str) -> None:
        self.ticker = ticker
        self.columns = _columns(ticker, time_zone)
        self.names = [column.name for column in self.columns]
        self.table = sa.Table(
            "combupy_points",
            sa.MetaData(),
            sa.Column("line", sa.BigInteger),
            *(staged for column in self.columns for staged in column.staged),
            prefixes=["TEMPORARY"],
            postgresql_on_commit="DROP",
        )
        self.copy_types = ["int8", *(t for column in self.columns for t in column.copy_types)]

    def records(self, rows: Points) -> Iterator[tuple[object, ...]]:
        """The staging table's records of `rows`: each row's number, then its staged values.
        Raises `RowError` at the first wrong row.

        Every form of input goes through here: it becomes numbered rows of values in the
        ticker's columns (`names`), and each row is staged the same way."""
        numbered = self._frame_rows(rows) if frames.is_frame(rows) else self._mapping_rows(rows)
        for line, values in numbered:
            yield (line, *self._staged(line, values))

    def _frame_rows(self, frame: frames.DataFrame) -> Iterator[tuple[int, Sequence[object]]]:
        """Each row of a pandas or a polars DataFrame, numbered from 1, as its values in the
        ticker's columns. Missing values are None."""
        given = frames.column_names(frame)
        problems = self._column_problems(None, given)
        twice = sorted({str(name) for name in given if given.count(name) > 1})
        if twice:
            columns, verb = ("column", "is") if len(twice) == 1 else ("columns", "are")
            problems.append(f"the {columns} {listed(twice)} {verb} given twice")
        if problems:
            raise RowError(problems)
        yield from enumerate(frames.rows(frame, self.names), start=1)

    def _mapping_rows(self, rows: Iterable[object]) -> Iterator[tuple[int, list[object]]]:
        """Each mapping of `rows`, numbered from 1, as its values in the ticker's columns."""
        expected = set(self.names)
        for line, row in enumerate(rows, start=1):
            if not isinstance(row, Mapping):
                raise RowError(
                    [f"row {line}: a row maps column names to values, not {type(row).__name__}"]
                )
            if row.keys() != expected:
                raise RowError(self._column_problems(line, row))
            yield line, [row[name] for name in self.names]

    def _staged(self, line: int, values: Sequence[object]) -> list[object]:
        """The staged values of a row's values in the ticker's columns. Raises `RowError` with
        every wrong value."""
        staged: list[object] = []
        problems = []
        for column, value in zip(self.columns, values, strict=True):
            try:
                staged.extend(column.stage(value))
            except _Refused as refused:
                problems.append(f"row {line}: {column.name}: {refused}")
        if problems:
            raise RowError(problems)
        return staged

    def _column_problems(self, line: int | None, given: Collection[object]) -> list[str]:
        """What is wrong with the columns `given`, in the row `line`, or in a frame (None)."""
        where = "" if line is None else f"row {line}: "
        missing = [name for name in self.names if name not in given]
        unknown = [str(name) for name in given if name not in self.names]
        stray_issue_ts = self.ticker.time_axis_mode == "single" and "issue_ts" in unknown
        unknown = [name for name in unknown if not (stray_issue_ts and name == "issue_ts")]
        problems = []
        if missing:
            columns = "column" if len(missing) == 1 else "columns"
            verb = "is" if len(missing) == 1 else "are"
            problems.append(f"{where}the {columns} {listed(missing)} {verb} missing")
        if unknown:
            columns = "column" if len(unknown) == 1 else "columns"
            verb = "is" if len(unknown) == 1 else "are"
            problems.append(
                f"{where}the {columns} {listed(unknown)} {verb} unknown:"
                f" {self.ticker.code}'s columns are {listed(self.names)}"
            )
        if stray_issue_ts:
            problems.append(
                f"{where}the column issue_ts is unknown: {self.ticker.code} is a single-axis"
                " ticker, so its points have no issue_ts"
            )
        return problems

    def entity_dimensions(self) -> list[tuple[int, EntityDimension]]:
        """The ticker's entity dimensions, with their positions."""
        return [
            (position, dimension)
            for position, dimension in enumerate(self.ticker.dimensions, start=1)
            if isinstance(dimension, EntityDimension)
        ]

    def entity_columns(self, position: int) -> tuple[sa.Column[Any], sa.Column[Any]]:
        """The columns of the entity dimension at `position`: the id, and the key."""
        return self.table.c[f"d{position}_id"], self.table.c[f"d{position}_key"]

    def series_values(self, entity: sa.Table) -> tuple[sa.FromClause, Column]:
        """The staging table joined to what its series' dimension values need, and the
        expression of those values, as `series.dimension_values` holds them."""
        source: sa.FromClause = self.table
        values: list[Column] = []
        for position, dimension in enumerate(self.ticker.dimensions, start=1):
            if isinstance(dimension, EntityDimension):
                ids, keys = self.entity_columns(position)
                keyed = entity.alias(f"keyed_{position}")
                source = source.outerjoin(keyed, keyed.c.key == keys)
                values.append(sa.cast(sa.func.coalesce(ids, keyed.c.id), sa.Text))
            else:
                values.append(self.table.c[f"d{position}"])
        return source, sa.cast(postgresql.array(values), postgresql.ARRAY(sa.Text))


def _columns(ticker: Ticker, time_zone: str) -> list[_Column]:
    """The columns of `ticker`'s points, in order."""
    columns = []
    for position, dimension in enumerate(ticker.dimensions, start=1):
        if isinstance(dimension, EntityDimension):
            staged: list[sa.Column[Any]] = [
                sa.Column(f"d{position}_id", sa.BigInteger),
                sa.Column(f"d{position}_key", sa.Text),
            ]
            columns.append(_Column(dimension.name, staged, ["int8", "text"], entity_value))
        else:
            staged = [sa.Column(f"d{position}", sa.Text)]
            columns.append(_Column(dimension.name, staged, ["text"], _text))
    instants = ["ref_ts", "issue_ts"] if ticker.time_axis_mode == "double" else ["ref_ts"]
    columns.extend(
        _Column(name, [sa.Column(name, TIMESTAMP())], ["timestamptz"], _instant(time_zone))
        for name in instants
    )
    value_type = ticker.value_type
    columns.append(
        _Column(
            "value",
            [sa.Column("value", VALUE_COLUMN_TYPES[value_type]())],
            [_COPY_TYPES[value_type]],
            _value(ticker.code, value_type),
        )
    )
    return columns


def _required(value: object) -> None:
    if value is None or value == "":
        raise _Refused("a value is required")


def entity_value(value: object) -> tuple[int | None, str | None]:
    """An entity dimension's value, given as an entity, an id or a key: the id, or else the key.
    Raises `ValueError` if it is none of them."""
    if isinstance(value, EntityType):
        return value.id, None
    if isinstance(value, int) and not isinstance(value, bool):
        return value, None
    _required(value)
    if isinstance(value, str):
        return None, value
    raise _Refused(f"an entity is given as an entity, an id or a key, not {value!r}")


def _text(value: object) -> tuple[str]:
    """A value dimension's value."""
    _required(value)
    if not isinstance(value, str):
        raise _Refused(f"the value must be text, not {value!r}")
    return (value,)


def _instant(time_zone: str) -> Callable[[object], tuple[datetime]]:
    """An instant's value: a naive one, a date or an ISO string is read in `time_zone`."""

    def stage(value: object) -> tuple[datetime]:
        if isinstance(value, datetime) and value.tzinfo is not None:
            return (value,)
        _required(value)
        if not isinstance(value, datetime | date | str):
            raise _Refused(f"an instant is a datetime, a date or an ISO string, not {value!r}")
        try:
            return (instant(value, time_zone),)
        except PeriodError as error:
            raise _Refused(str(error)) from None

    return stage


_INT8 = range(-(2**63), 2**63)


def _value(code: str, value_type: ValueType) -> Callable[[object], tuple[object]]:
    """A point's value, of the ticker's value type. None is a point known to be missing."""

    def wrong(value: object, kind: str) -> _Refused:
        return _Refused(f"{code} holds {value_type} values, and {value!r} is not {kind}")

    def number(value: object) -> bool:
        return isinstance(value, int | float | Decimal) and not isinstance(value, bool)

    def stage(value: object) -> tuple[object]:
        if value is None:
            return (None,)
        match value_type:
            case "float" if number(value):
                return (float(cast(float, value)),)
            case "float":
                raise wrong(value, "a number")
            case "int" if isinstance(value, int) and not isinstance(value, bool):
                if value not in _INT8:
                    raise _Refused(f"{value} is too large for an int value")
                return (value,)
            case "int":
                raise wrong(value, "a whole number")
            case "numeric" if number(value):
                return (value if isinstance(value, Decimal) else Decimal(str(value)),)
            case "numeric":
                raise wrong(value, "a number")
            case "bool" if isinstance(value, bool):
                return (value,)
            case "bool":
                raise wrong(value, "true or false")
            case "text" if isinstance(value, str):
                return (value,)
            case _:
                raise wrong(value, "text")

    return stage
