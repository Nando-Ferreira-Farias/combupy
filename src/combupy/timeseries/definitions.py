"""What a ticker is: its code and labels, value type, time axis mode, dimensions and data table.

A `Ticker` is both what a data engineer asks for and what the time-series catalog gives back. An
entity dimension's entity type may be written as its class or its code. A definition read from
the catalog holds codes, and its dimensions as a tuple, so that it compares equal to one written
with codes.

`problems` checks a definition against the entity catalog without the database: everything about
a ticker except how it fits the tickers and data tables that already exist.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from combupy.catalog import Catalog
from combupy.models import EntityTypeMeta
from combupy.text import listed

type ValueType = Literal["float", "int", "numeric", "bool", "text"]
type TimeAxisMode = Literal["single", "double"]

VALUE_TYPES: tuple[ValueType, ...] = ("float", "int", "numeric", "bool", "text")
"""What a ticker's values may be: floating-point or whole numbers, exact decimals, true or false,
or text."""

TIME_AXIS_MODES: tuple[TimeAxisMode, ...] = ("single", "double")
"""`single`: points carry `ref_ts` only. `double`: they carry `ref_ts` and `issue_ts`."""

POINT_COLUMNS = ("series_id", "ref_ts", "issue_ts", "value")
"""The columns of a data table, which no dimension may be named after."""

CATALOG_TABLES = ("ticker", "ticker_dimension", "series", "series_entity", "alembic_version")
"""The tables of the time-series schema that are not data tables."""

_NAME = re.compile(r"[a-z][a-z0-9_]*")
_MAX_NAME_LENGTH = 63
"""PostgreSQL's limit on the length of a name."""


class TickerError(ValueError):
    """A ticker is refused. `problems` lists every reason."""

    def __init__(self, code: str, problems: Sequence[str]) -> None:
        self.code = code
        self.problems = list(problems)
        super().__init__(f"the ticker {code} is refused:" + "".join(f"\n  {p}" for p in problems))


@dataclass(frozen=True)
class EntityDimension:
    """A dimension whose values are entities of one entity type (or of its subtypes).

    `entity_type` is the entity type, as its class or its code.
    """

    name: str
    entity_type: EntityTypeMeta | str

    @property
    def entity_type_code(self) -> str:
        if isinstance(self.entity_type, str):
            return self.entity_type
        return str(self.entity_type._meta.code)


@dataclass(frozen=True)
class ValueDimension:
    """A dimension whose values are plain text, such as a scenario or the source of the data."""

    name: str


type Dimension = EntityDimension | ValueDimension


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

    def normalized(self) -> Ticker:
        """The same ticker, with entity types as codes."""
        return Ticker(
            self.code,
            self.name,
            self.value_type,
            self.time_axis_mode,
            self.data_table,
            [_normalized(dimension) for dimension in self.dimensions],
            self.description,
            self.unit,
        )


def _normalized(dimension: Dimension) -> Dimension:
    if isinstance(dimension, EntityDimension):
        return EntityDimension(dimension.name, dimension.entity_type_code)
    return dimension


def problems(ticker: Ticker, catalog: Catalog) -> list[str]:
    """What is wrong with `ticker` on its own, against the entity `catalog`."""
    found = []
    if not ticker.code or any(character.isspace() for character in ticker.code):
        found.append(f"the code must be some text without spaces, not {ticker.code!r}")
    if not ticker.name.strip():
        found.append("the name can't be empty")
    if ticker.value_type not in VALUE_TYPES:
        found.append(
            f"the value type must be {listed(VALUE_TYPES, 'or')}, not {ticker.value_type!r}"
        )
    if ticker.time_axis_mode not in TIME_AXIS_MODES:
        found.append(
            f"the time axis mode must be {listed(TIME_AXIS_MODES, 'or')},"
            f" not {ticker.time_axis_mode!r}"
        )
    if problem := _name_problem("the data table", ticker.data_table, CATALOG_TABLES):
        found.append(problem)
    names = [dimension.name for dimension in ticker.dimensions]
    for position, dimension in enumerate(ticker.dimensions):
        subject = f"the dimension {dimension.name}"
        if problem := _name_problem(subject, dimension.name, POINT_COLUMNS):
            found.append(problem)
        if dimension.name in names[:position]:
            found.append(f"{subject} is given more than once")
        if isinstance(dimension, EntityDimension):
            code = dimension.entity_type_code
            if code not in catalog.entity_types:
                found.append(f"{subject}: there is no entity type {code}")
    return found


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
