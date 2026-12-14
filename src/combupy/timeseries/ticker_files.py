"""The ticker files: the project's tickers, declared at the root of the data folder::

    tickers.tsv             code, name, description, unit, value_type, time_axis_mode, data_table:
                            one ticker per row
    ticker_dimensions.tsv   ticker, name, kind, entity_type, default: one dimension of a ticker per
                            row, each ticker's in the order of the rows

`description` and `unit` may be left out (empty). A dimension's `kind` is `entity` or `value`; an
entity dimension names its entity type, and a value dimension none. `default` is the value that
a ticker's existing series take when `apply` adds the dimension: a key for an entity dimension, as
references are in dataset files, and any text for a value dimension. A ticker with series needs
one for each dimension added to it. The files follow the data contract's TSV format (see
`combupy.data_contract`), and hold no instants.

`read_ticker_files` reads them into the tickers they declare (`DesiredTickers`), collecting every
problem with its file, line and column, as `read_folder` does a dataset folder.
`validate_ticker_files` (`combupy validate`) checks them offline, without the database: whether a
ticker has series isn't known there, so a default is checked wherever one is given, and an entity
dimension's against the claims of the dataset folders given. A key they claim must be an entity
of the dimension's entity type (or a subtype); a key none of them claims is a warning, as another
dataset must claim it.

Reading needs the project's catalog (see `combupy.setup`), never its database.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from combupy.data_contract import TICKER_FILES, DataContractError, Problem, Row, read_table
from combupy.facts import DesiredState
from combupy.registry import current
from combupy.state import RegistryState
from combupy.text import listed
from combupy.timeseries.definitions import (
    DIMENSION_KINDS,
    Dimension,
    EntityDimension,
    Ticker,
    TimeAxisMode,
    ValueDimension,
    ValueType,
    code_problem,
    data_table_problem,
    dimension_name_problem,
    time_axis_mode_problem,
    value_type_problem,
)

TICKER_COLUMNS = (
    "code",
    "name",
    "description",
    "unit",
    "value_type",
    "time_axis_mode",
    "data_table",
)
"""The columns of `tickers.tsv`, in the order a file writes them."""

DIMENSION_COLUMNS = ("ticker", "name", "kind", "entity_type", "default")
"""The columns of `ticker_dimensions.tsv`, in the order a file writes them."""

TICKERS_FILE, DIMENSIONS_FILE = TICKER_FILES

_TICKER_REQUIRED = ("code", "name", "value_type", "time_axis_mode", "data_table")
_DIMENSION_REQUIRED = ("ticker", "name", "kind")


@dataclass(frozen=True)
class DesiredTickers:
    """The tickers the ticker files declare, ordered by code, with entity types as codes, and
    the defaults they give dimensions."""

    tickers: tuple[Ticker, ...] = ()
    defaults: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    """The default of each dimension that has one, by ticker code, then by dimension name."""


@dataclass(frozen=True)
class EntityDefault:
    """An entity dimension's default, a key, and the row of `ticker_dimensions.tsv` giving it."""

    file: Path
    line: int
    dimension: EntityDimension
    key: str


@dataclass(frozen=True)
class TickerFilesReading:
    """What reading the ticker files found: the tickers of the rows without a problem, and every
    problem."""

    folder: Path
    state: DesiredTickers
    problems: tuple[Problem, ...]
    entity_defaults: tuple[EntityDefault, ...]
    """The entity dimensions' defaults, in the order of the rows."""

    def desired_tickers(self) -> DesiredTickers:
        """The tickers the files declare. Raises `DataContractError` if they have problems."""
        if self.problems:
            raise DataContractError(self.folder, self.problems)
        return self.state


def read_ticker_files(folder: str | os.PathLike[str]) -> TickerFilesReading:
    """Read the ticker files in `folder`, the data folder, with the current registry's catalog.

    A file that isn't there declares nothing.
    """
    root = Path(folder)
    problems: list[Problem] = []
    stated: set[str] = set()
    tickers: dict[str, Ticker] = {}
    path = root / TICKERS_FILE
    if path.is_file():
        rows, header_problems = read_table(path, TICKER_COLUMNS, _TICKER_REQUIRED, "")
        problems += header_problems
        for row in rows:
            ticker = _ticker(row, stated)
            if ticker is not None and not row.problems:
                tickers[ticker.code] = ticker
            problems += row.problems
    dimensions: dict[str, list[Dimension]] = {code: [] for code in tickers}
    defaults: dict[str, dict[str, str]] = {}
    entity_defaults: list[EntityDefault] = []
    path = root / DIMENSIONS_FILE
    if path.is_file():
        rows, header_problems = read_table(path, DIMENSION_COLUMNS, _DIMENSION_REQUIRED, "")
        problems += header_problems
        named: dict[str, set[str]] = {}
        for row in rows:
            code, dimension = _dimension(row, stated, named)
            if dimension is not None and not row.problems and code in tickers:
                dimensions[code].append(dimension)
                if (default := row.optional("default")) is not None:
                    defaults.setdefault(code, {})[dimension.name] = default
                    if isinstance(dimension, EntityDimension):
                        entity_defaults.append(EntityDefault(path, row.line, dimension, default))
            problems += row.problems
    state = DesiredTickers(
        tuple(
            Ticker(
                ticker.code,
                ticker.name,
                ticker.value_type,
                ticker.time_axis_mode,
                ticker.data_table,
                dimensions[code],
                ticker.description,
                ticker.unit,
            )
            for code, ticker in sorted(tickers.items())
        ),
        defaults,
    )
    return TickerFilesReading(root, state, tuple(problems), tuple(entity_defaults))


def _ticker(row: Row, stated: set[str]) -> Ticker | None:
    """The ticker a row of `tickers.tsv` declares, adding its code to `stated`, the codes of the
    rows before it."""
    code = row.text("code")
    if code and (problem := code_problem(code)):
        row.problem("code", problem)
    elif code in stated:
        row.problem("code", f"the ticker {code} appears more than once")
    elif code:
        stated.add(code)
    name = row.text("name")
    checked = {
        column: row.text(column) for column in ("value_type", "time_axis_mode", "data_table")
    }
    for column, check in (
        ("value_type", value_type_problem),
        ("time_axis_mode", time_axis_mode_problem),
        ("data_table", data_table_problem),
    ):
        if checked[column] and (problem := check(checked[column])):
            row.problem(column, problem)
    if row.problems:
        return None
    value_type: ValueType = checked["value_type"]  # type: ignore[assignment]
    time_axis_mode: TimeAxisMode = checked["time_axis_mode"]  # type: ignore[assignment]
    return Ticker(
        code,
        name,
        value_type,
        time_axis_mode,
        checked["data_table"],
        description=row.cells.get("description", ""),
        unit=row.cells.get("unit", ""),
    )


def _dimension(
    row: Row, stated: set[str], named: dict[str, set[str]]
) -> tuple[str, Dimension | None]:
    """The ticker code a row of `ticker_dimensions.tsv` names, and the dimension it declares.
    `stated` holds the codes of `tickers.tsv`, and `named` each ticker's dimensions so far."""
    code = row.text("ticker")
    if code and code not in stated:
        row.problem("ticker", f"there is no ticker {code} in tickers.tsv")
    name = row.text("name")
    if name and (problem := dimension_name_problem(name)):
        row.problem("name", problem)
    elif name in named.setdefault(code, set()):
        row.problem("name", f"{code} has the dimension {name} more than once")
    elif name:
        named[code].add(name)
    kind = row.text("kind")
    if kind and kind not in DIMENSION_KINDS:
        row.problem("kind", f"the kind must be {listed(DIMENSION_KINDS, 'or')}, not {kind!r}")
    entity_type = row.optional("entity_type")
    if kind == "entity" and entity_type is None:
        row.problem("entity_type", "an entity dimension needs an entity type")
    elif kind == "entity" and entity_type not in current().catalog.entity_types:
        row.problem("entity_type", f"there is no entity type {entity_type}")
    elif kind == "value" and entity_type is not None:
        row.problem("entity_type", "a value dimension has no entity type")
    if row.problems:
        return code, None
    if entity_type is not None:
        return code, EntityDimension(name, entity_type)
    return code, ValueDimension(name)


@dataclass(frozen=True)
class TickerFilesValidation:
    """What validating the ticker files offline found."""

    reading: TickerFilesReading
    wrong_defaults: tuple[Problem, ...]
    """The entity dimensions' defaults that the dataset folders claim as entities of another
    entity type."""
    unclaimed: tuple[Problem, ...]
    """The entity dimensions' defaults that no dataset folder claims: another dataset must claim
    each of them. Warnings, not errors."""

    @property
    def errors(self) -> int:
        """How many problems the files have."""
        return len(self.reading.problems) + len(self.wrong_defaults)


def validate_ticker_files(
    folder: str | os.PathLike[str], states: Iterable[DesiredState]
) -> TickerFilesValidation:
    """Read the ticker files in `folder`, the data folder, and check the entity dimensions'
    defaults against the claims of the dataset folders' desired `states`, offline."""
    reading = read_ticker_files(folder)
    catalog = current().catalog
    claimed = RegistryState()
    for state in states:
        claimed = claimed.replace(state)
    entities = claimed.entities(catalog)
    wrong, unclaimed = [], []
    for default in reading.entity_defaults:
        entity = entities.get(default.key)
        expected = default.dimension.entity_type_code
        if entity is None:
            message = (
                f"{default.key}: no dataset folder claims it, so another dataset must claim it"
            )
            unclaimed.append(Problem(default.file, default.line, "default", message))
        elif entity.type not in catalog.subtypes(expected):
            message = f"{default.key} is a {entity.type}, not a {expected}"
            wrong.append(Problem(default.file, default.line, "default", message))
    return TickerFilesValidation(reading, tuple(wrong), tuple(unclaimed))
