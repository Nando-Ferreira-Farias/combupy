"""What a ticker is: its code and labels, value type, time axis mode, dimensions and data table.

A `Ticker` is both what a data engineer asks for and what the database gives back. An entity
dimension's entity type may be written as its class or its code. A definition read from the
database holds codes, and its dimensions as a tuple, so that it compares equal to one written
with codes.

`entity_value` and `text_value` read a value of an entity dimension and of a value dimension, as
the point writer and the store take them.

`problems` checks a definition against the entity catalog without the database: everything about
a ticker except how it fits the tickers and data tables that already exist. `change_problems`
compares a ticker's definition with a change to it, as `update_ticker` and the ticker plan both
do, and `entity_problem` says why an entity can't be a value of an entity dimension.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import ClassVar, Literal

from combupy.catalog import Catalog
from combupy.models import EntityType, EntityTypeMeta
from combupy.text import listed

type ValueType = Literal["float", "int", "numeric", "bool", "text"]
type TimeAxisMode = Literal["single", "double"]
type DimensionKind = Literal["entity", "value"]

VALUE_TYPES: tuple[ValueType, ...] = ("float", "int", "numeric", "bool", "text")
"""What a ticker's values may be: floating-point or whole numbers, exact decimals, true or false,
or text."""

TIME_AXIS_MODES: tuple[TimeAxisMode, ...] = ("single", "double")
"""`single`: points carry `ref_ts` only. `double`: they carry `ref_ts` and `issue_ts`."""

DIMENSION_KINDS: tuple[DimensionKind, ...] = ("entity", "value")
"""`entity`: an entity dimension. `value`: a value dimension."""

POINT_COLUMNS = ("series_id", "ref_ts", "issue_ts", "value")
"""The columns of a data table, which no dimension may be named after."""

TICKER_TABLES = ("ticker", "ticker_dimension", "series", "series_entity", "alembic_version")
"""The tables of the time-series schema that are not data tables."""

_NAME = re.compile(r"[a-z][a-z0-9_]*")
_MAX_NAME_LENGTH = 63
"""PostgreSQL's limit on the length of a name."""


class RefusedError(ValueError):
    """Something asked of the ticker `ticker` (its code) is refused. `problems` lists every
    reason.

    Each subclass names what it refuses in `refused`, a format of `ticker`."""

    refused: ClassVar[str]

    def __init__(self, ticker: str, problems: Sequence[str]) -> None:
        self.ticker = ticker
        self.problems = list(problems)
        super().__init__(
            f"{self.refused.format(ticker=ticker)} refused:" + "".join(f"\n  {p}" for p in problems)
        )


class TickerError(RefusedError):
    """A ticker, or a change to it, is refused. `problems` lists every reason."""

    refused = "the ticker {ticker} is"


@dataclass(frozen=True)
class EntityDimension:
    """A dimension whose values are entities of one entity type (or of its subtypes).

    `entity_type` is the entity type, as its class or its code.
    """

    name: str
    entity_type: EntityTypeMeta | str
    kind: ClassVar[DimensionKind] = "entity"

    @property
    def entity_type_code(self) -> str:
        if isinstance(self.entity_type, str):
            return self.entity_type
        return str(self.entity_type._meta.code)


@dataclass(frozen=True)
class ValueDimension:
    """A dimension whose values are plain text, such as a scenario or the source of the data."""

    name: str
    kind: ClassVar[DimensionKind] = "value"


type Dimension = EntityDimension | ValueDimension


@dataclass(frozen=True)
class PointKind:
    """The kind of point a ticker has, and a data table holds: a value type, on a time axis."""

    value_type: ValueType
    time_axis_mode: TimeAxisMode

    def mismatches(self, storage: Storage) -> list[str]:
        """Why the points that `storage` says a ticker has can't go in a data table that holds
        this kind of point, if they can't."""
        found = []
        name, kind = storage.data_table, storage.kind
        if kind.value_type != self.value_type:
            found.append(
                f"the data table {name} holds {self.value_type} points, not {kind.value_type}"
                " points"
            )
        if kind.time_axis_mode != self.time_axis_mode:
            found.append(
                f"the data table {name} holds {self.time_axis_mode}-axis points,"
                f" not {kind.time_axis_mode}-axis points"
            )
        return found


@dataclass(frozen=True)
class Storage:
    """Where a ticker's points are stored, and what they are: the name of its data table, and
    its kind of point."""

    data_table: str
    kind: PointKind


@dataclass(frozen=True)
class Ticker:
    """A kind of time series: its code, labels, value type, time axis mode, data table, and the
    dimensions that tell its series apart, in order."""

    code: str
    name: str
    value_type: ValueType
    time_axis_mode: TimeAxisMode
    data_table: str
    """The data table, in TIMESERIES_SCHEMA, that the ticker's points are stored in. Tickers of the
    same value type and time axis mode may share one."""
    dimensions: Sequence[Dimension] = ()
    description: str = ""
    unit: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "dimensions", tuple(self.dimensions))

    @property
    def storage(self) -> Storage:
        """Where the ticker's points are stored, and what they are."""
        return Storage(self.data_table, PointKind(self.value_type, self.time_axis_mode))

    def normalized(self) -> Ticker:
        """The same ticker, with entity types as codes."""
        return dataclasses.replace(
            self, dimensions=[_normalized(dimension) for dimension in self.dimensions]
        )


def dimensions_named(names: Sequence[str]) -> str:
    """`dimension a`, or `dimensions a and b`."""
    return f"dimension{'s' if len(names) > 1 else ''} {listed(names)}"


def _normalized(dimension: Dimension) -> Dimension:
    if isinstance(dimension, EntityDimension):
        return EntityDimension(dimension.name, dimension.entity_type_code)
    return dimension


class RefusedValue(ValueError):
    """A value can't be a dimension's, or a point's. Its message says why."""


def entity_value(value: object) -> tuple[int | None, str | None]:
    """An entity dimension's value, given as an entity, an id or a key: the id, or else the key.
    Raises `RefusedValue` if it is none of them."""
    if isinstance(value, EntityType):
        return value.id, None
    if isinstance(value, int) and not isinstance(value, bool):
        return value, None
    required(value)
    if isinstance(value, str):
        return None, value
    raise RefusedValue(f"an entity is given as an entity, an id or a key, not {value!r}")


def text_value(value: object) -> str:
    """A value dimension's value, some text. Raises `RefusedValue` if it is anything else."""
    required(value)
    if not isinstance(value, str):
        raise RefusedValue(f"the value must be text, not {value!r}")
    return value


def required(value: object) -> None:
    """Raise `RefusedValue` if `value` is missing: None, or empty text."""
    if value is None or value == "":
        raise RefusedValue("a value is required")


def problems(ticker: Ticker, catalog: Catalog) -> list[str]:
    """What is wrong with `ticker` on its own, against the entity `catalog`."""
    found = [
        problem
        for problem in (
            code_problem(ticker.code),
            None if ticker.name.strip() else "the name can't be empty",
            value_type_problem(ticker.value_type),
            time_axis_mode_problem(ticker.time_axis_mode),
            data_table_problem(ticker.data_table),
        )
        if problem is not None
    ]
    names = [dimension.name for dimension in ticker.dimensions]
    for position, dimension in enumerate(ticker.dimensions):
        subject = f"the dimension {dimension.name}"
        if problem := dimension_name_problem(dimension.name):
            found.append(problem)
        if dimension.name in names[:position]:
            found.append(f"{subject} is given more than once")
        if isinstance(dimension, EntityDimension):
            code = dimension.entity_type_code
            if code not in catalog.entity_types:
                found.append(f"{subject}: there is no entity type {code}")
    return found


def code_problem(code: str) -> str | None:
    """What is wrong with `code` as a ticker's code, if anything."""
    if not code or any(character.isspace() for character in code):
        return f"the code must be some text without spaces, not {code!r}"
    return None


def value_type_problem(value_type: str) -> str | None:
    """What is wrong with `value_type` as a ticker's value type, if anything."""
    if value_type not in VALUE_TYPES:
        return f"the value type must be {listed(VALUE_TYPES, 'or')}, not {value_type!r}"
    return None


def time_axis_mode_problem(time_axis_mode: str) -> str | None:
    """What is wrong with `time_axis_mode` as a ticker's time axis mode, if anything."""
    if time_axis_mode not in TIME_AXIS_MODES:
        return f"the time axis mode must be {listed(TIME_AXIS_MODES, 'or')}, not {time_axis_mode!r}"
    return None


def data_table_problem(name: str) -> str | None:
    """What is wrong with `name` as the name of a data table, if anything."""
    return _name_problem("the data table", name, TICKER_TABLES)


def dimension_name_problem(name: str) -> str | None:
    """What is wrong with `name` as the name of a dimension, if anything."""
    return _name_problem(f"the dimension {name}", name, POINT_COLUMNS)


FROZEN_FIELDS = ("code", "value_type", "time_axis_mode", "data_table")
"""The fields of a ticker that can't change once it has series, so that stored points never change
meaning."""


def frozen_problems(stored: Ticker, changed: Ticker) -> list[str]:
    """The changes from `stored` to `changed` that a ticker with series refuses: one per frozen
    field that differs."""
    found = []
    for field in FROZEN_FIELDS:
        before, after = getattr(stored, field), getattr(changed, field)
        if before != after:
            label = field.replace("_", " ")
            found.append(
                f"the ticker has series, so its {label} can't change from {before} to {after}"
            )
    return found


def change_problems(
    stored: Ticker, changed: Ticker, defaults: Collection[str], *, has_series: bool
) -> tuple[list[Dimension], list[str]]:
    """The dimensions that `changed` appends to `stored`, and why the change from `stored` to
    `changed` (both `Ticker.normalized`) is refused, if it is, whatever the database holds: a
    frozen field of a ticker with series; a dimension removed, renamed, reordered or changed; a
    dimension appended to a ticker with series that `defaults`, the names of the dimensions given
    a default, leaves out."""
    found = frozen_problems(stored, changed) if has_series else []
    added, refused = dimension_changes(stored.dimensions, changed.dimensions)
    found += refused
    if has_series:
        found += [
            f"the ticker has series, so the new dimension {dimension.name} needs a default"
            for dimension in added
            if dimension.name not in defaults
        ]
    return added, found


def entity_problem(
    dimension: EntityDimension, entity: str, entity_type: str | None, catalog: Catalog
) -> str | None:
    """Why `entity` (a key, or `with the id <id>`) can't be a value of `dimension`, if it can't:
    there is no such entity (`entity_type` is None), or its entity type, `entity_type`, is neither
    the dimension's nor a subtype of it."""
    if entity_type is None:
        return f"there is no entity {entity}"
    if entity_type not in catalog.subtypes(dimension.entity_type_code):
        return f"{entity} is a {entity_type}, not a {dimension.entity_type_code}"
    return None


def dimension_changes(
    stored: Sequence[Dimension], changed: Sequence[Dimension]
) -> tuple[list[Dimension], list[str]]:
    """The new dimensions of `changed`, and why `changed` is refused as the dimensions of a
    ticker whose dimensions are `stored`, if it is. Entity types are codes in both
    (`Ticker.normalized`).

    Dimensions may only be appended. Removing, renaming, reordering or changing one of the
    `stored` dimensions is refused. A dimension at the position of one that `changed` lacks, with
    a name that `stored` lacks, is taken as that one renamed.
    """
    stored_names = [dimension.name for dimension in stored]
    changed_names = [dimension.name for dimension in changed]
    renamed = {
        old.name: new.name
        for old, new in zip(stored, changed, strict=False)
        if old.name not in changed_names and new.name not in stored_names
    }
    found = [
        f"the dimension {name} can't be removed"
        for name in stored_names
        if name not in changed_names and name not in renamed
    ]
    found.extend(f"the dimension {old} can't be renamed {new}" for old, new in renamed.items())
    stored_as = {new: old for old, new in renamed.items()} | {name: name for name in stored_names}
    kept = [stored_as[name] for name in changed_names if name in stored_as]
    if kept != [name for name in stored_names if name in kept]:
        found.append(f"the dimensions can't be reordered: they are {listed(stored_names)}")
    by_name = {dimension.name: dimension for dimension in stored}
    for dimension in changed:
        if dimension.name in by_name and (
            problem := _kind_change(by_name[dimension.name], dimension)
        ):
            found.append(problem)
    added = [dimension for dimension in changed if dimension.name not in stored_as]
    last_kept = max(
        (position for position, name in enumerate(changed_names) if name in stored_as),
        default=-1,
    )
    found.extend(
        f"the new dimension {dimension.name} must come after the existing ones"
        for dimension in added
        if changed_names.index(dimension.name) < last_kept
    )
    return added, found


def _kind_change(stored: Dimension, changed: Dimension) -> str | None:
    """Why the dimension `stored` can't become `changed`, if it can't."""
    subject = f"the dimension {stored.name}"
    match stored, changed:
        case EntityDimension(), EntityDimension() if (
            stored.entity_type_code != changed.entity_type_code
        ):
            return (
                f"{subject} can't change its entity type from {stored.entity_type_code} to"
                f" {changed.entity_type_code}"
            )
        case ValueDimension(), EntityDimension():
            return f"{subject} can't become an entity dimension"
        case EntityDimension(), ValueDimension():
            return f"{subject} can't become a value dimension"
    return None


def _name_problem(subject: str, name: str, reserved: Sequence[str]) -> str | None:
    """What is wrong with `name` as the name of a data table or a dimension, if anything."""
    if not _NAME.fullmatch(name) or len(name) > _MAX_NAME_LENGTH:
        return (
            f"{subject} must be named in lower-case letters, digits and underscores, starting"
            f" with a letter, in at most {_MAX_NAME_LENGTH} characters, not {name!r}"
        )
    if name in reserved:
        return f"{subject} can't be named {name}: {listed(reserved, 'and')} are taken"
    return None
