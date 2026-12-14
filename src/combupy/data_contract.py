"""The data contract: a dataset written as a folder of TSV files, read into its desired state::

    reading = read_folder("data/test.sample")
    plan = sync(reading.desired_state())

A dataset folder holds::

    _dataset.tsv                  field, value: the dataset's key and kind (curated, source or
                                  derived), and optionally its priority (default 0), timezone
                                  (default TIME_ZONE) and description, one field per row
    entity/<entity type>.tsv      key, name, exists_from, exists_to: the dataset's claims
    attribute/<entity type>.tsv   key, valid_from, valid_to, then the attributes the entity type
                                  declares itself: versions of them
    hierarchy/<hierarchy>.tsv     child, parent, valid_from, valid_to: edges (no parent: a root)
    relation/<relation>.tsv       its entity columns, valid_from, valid_to, then its other
                                  columns: versions of the relation
    alias/<scheme>.tsv            key, code, valid_from, valid_to: aliases in the scheme

Each file's columns follow from the catalog (`header` lists them), so adding an attribute to the
catalog adds its column. A file may write its columns in any order, and leave out the columns of
attributes that may be null. Files hold keys, never ids: a reference column, named after its
attribute, holds an entity's key, and a code column a code. A plain date is the first instant of
that local day in the dataset's time zone (or TIME_ZONE when it has none), a full ISO timestamp
is accepted too, and an empty cell in a `*_from` or `*_to` column is an open end. Any other
empty cell is null.

A file is UTF-8 text, one row per line, cells separated by TABs; the first line is its header.
Lines may end in CRLF, blank lines are skipped, and cells are trimmed.

Reading collects every problem it meets, each with its file, line and column, rather than
stopping at the first: unknown files and columns, missing required columns, unreadable values.
A row with a problem is left out, as is every row of a file whose header has one, and the rest
of the folder is still read. `FolderReading.state` holds what the rows without a problem state,
for checking them further (with `combupy.rules`); `FolderReading.desired_state()` refuses a
folder with any problem. Reading checks what one file says on its own; the rules check facts
against each other (overlaps, lifetimes, hierarchy rules, the types of references).

`validate_folder` (`combupy validate`) reads a folder and checks its facts with the rules,
offline: against each other and the lifetimes and types that the folder's own claims give, never
against the registry. A key that the folder references without claiming it is no error, but a
warning (`FolderValidation.unclaimed`): another dataset must claim it, and nothing else about it
can be checked offline. `dataset_folders` finds the dataset folders in a folder, such as
DATA_DIR.

Reading needs the project's catalog and settings (see `combupy.setup`), never its database.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePath, PurePosixPath
from typing import Any, cast

from combupy import conf, rules
from combupy.catalog import Catalog, EntityTypeInfo
from combupy.facts import (
    Alias,
    AttributeVersion,
    Claim,
    Dataset,
    DatasetKind,
    DesiredState,
    Edge,
    Fact,
    RelationVersion,
)
from combupy.models import Attribute, Code
from combupy.periods import PeriodError, instant
from combupy.registry import current
from combupy.rules import Violation
from combupy.schema.tables import DATASET_KINDS
from combupy.state import RegistryState
from combupy.text import listed


@dataclass(frozen=True)
class Problem:
    """Something wrong in a dataset folder, and where: its file, line and column.

    `line` counts from 1, the header's line, and is None for a problem with the whole file.
    `column` is the column's name in the header, None for a problem with the whole line.
    """

    file: Path
    line: int | None
    column: str | None
    message: str

    def __str__(self) -> str:
        where = str(self.file) if self.line is None else f"{self.file}:{self.line}"
        column = "" if self.column is None else f"{self.column}: "
        return f"{where}: {column}{self.message}"


class DataContractError(Exception):
    """A dataset folder has problems. `problems` lists every one."""

    def __init__(self, folder: Path, problems: Sequence[Problem]) -> None:
        self.folder = folder
        self.problems = list(problems)
        count = "a problem" if len(problems) == 1 else f"{len(problems)} problems"
        super().__init__(f"{folder} has {count}:" + "".join(f"\n  {p}" for p in problems))


@dataclass(frozen=True)
class FolderReading:
    """What reading a dataset folder found: what its rows state, and every problem."""

    folder: Path
    state: DesiredState | None
    """What the folder's rows without a problem state. None when the folder states no dataset
    that can be read."""
    problems: tuple[Problem, ...]

    def desired_state(self) -> DesiredState:
        """The folder's desired state. Raises `DataContractError` if the folder has problems."""
        if self.state is None or self.problems:
            raise DataContractError(self.folder, self.problems)
        return self.state


def read_folder(folder: str | os.PathLike[str]) -> FolderReading:
    """Read the dataset folder `folder` with the current registry's catalog and TIME_ZONE."""
    root = Path(folder)
    dataset_file = root / "_dataset.tsv"
    if not root.is_dir():
        return FolderReading(root, None, (Problem(root, None, None, "there is no such folder"),))
    if not dataset_file.is_file():
        problem = "there is no _dataset.tsv, so this is not a dataset folder"
        return FolderReading(root, None, (Problem(dataset_file, None, None, problem),))
    registry = current()
    problems: list[Problem] = []
    fields = _fields(dataset_file, problems)
    dataset = None if problems else _dataset(fields)
    time_zone = fields.get("timezone") or registry.settings.TIME_ZONE
    facts: list[Fact] = []
    data_folder = root.resolve() == registry.settings.DATA_DIR.resolve()
    for path in _entries(root):
        if path.name == "_dataset.tsv" or (data_folder and path.name in TICKER_FILES):
            continue
        if path.name not in _LAYOUTS or not path.is_dir():
            problems.append(_unknown(path, _DATASET_FOLDER))
            continue
        for file in _entries(path):
            if file.is_dir():
                problems.append(_unknown(file, _holds(path.name)))
                continue
            try:
                layout = _layout(registry.catalog, path.name, file)
            except LookupError as error:
                problems.append(Problem(file, None, None, str(error.args[0])))
                continue
            rows, header_problems = read_table(file, layout.columns, layout.required, time_zone)
            problems += header_problems
            for row in rows:
                fact = None if row.problems else layout.read(row)
                if fact is not None and not row.problems:
                    facts.append(fact)
                problems += row.problems
    state = None if dataset is None else DesiredState(dataset).with_facts(facts)
    return FolderReading(root, state, tuple(problems))


TICKER_FILES = ("tickers.tsv", "ticker_dimensions.tsv")
"""The files at the root of the data folder that declare the project's tickers (see
`combupy.timeseries.ticker_files`). They belong to no dataset folder, even when the data folder is
one."""


def has_ticker_files(root: Path) -> bool:
    """Whether the folder `root` holds a ticker file."""
    return any((root / name).is_file() for name in TICKER_FILES)


def dataset_folders(root: Path) -> list[Path]:
    """Every dataset folder under `root`, `root` included: each folder that holds a
    `_dataset.tsv`, at any depth, sorted. Hidden folders are left out."""
    return sorted(
        file.parent
        for file in root.rglob("_dataset.tsv")
        if file.is_file()
        and not any(part.startswith(".") for part in file.parent.relative_to(root).parts)
    )


@dataclass(frozen=True)
class FolderValidation:
    """What validating a dataset folder offline found."""

    reading: FolderReading
    violations: tuple[Violation, ...]
    """The rules that the folder's facts break among themselves."""
    unclaimed: tuple[str, ...]
    """The keys that the folder references but doesn't claim, sorted: another dataset must
    claim each of them."""

    @property
    def errors(self) -> int:
        """How many problems and violations the folder has."""
        return len(self.reading.problems) + len(self.violations)


def validate_folder(folder: str | os.PathLike[str]) -> FolderValidation:
    """Read the dataset folder `folder` and check its facts with the rules, offline."""
    reading = read_folder(folder)
    if reading.state is None:
        return FolderValidation(reading, (), ())
    state = RegistryState().replace(reading.state)
    violations, unclaimed = rules.check_offline(state, current().catalog)
    return FolderValidation(reading, tuple(violations), tuple(u.key for u in unclaimed))


def header(file: str) -> tuple[str, ...]:
    """The columns of `file`, a file of a dataset folder such as `attribute/site.tsv`, in the
    order a file writes them, as the current registry's catalog makes them.

    Raises `LookupError` saying why a dataset folder can't hold the file.
    """
    parts = PurePosixPath(file).parts
    if parts == ("_dataset.tsv",):
        return _DATASET_COLUMNS
    if len(parts) != 2 or parts[0] not in _LAYOUTS:
        raise LookupError(f"unknown file; {_DATASET_FOLDER}")
    return _layout(current().catalog, parts[0], PurePosixPath(parts[1])).columns


def _layout(catalog: Catalog, directory: str, file: PurePath) -> _Layout:
    """The layout of `file` in the folder `directory` of a dataset folder. Raises `LookupError`
    saying why there is none."""
    if file.suffix != ".tsv":
        raise LookupError(f"unknown file; {_holds(directory)}")
    return _LAYOUTS[directory](catalog, file.stem)


def _holds(directory: str) -> str:
    return f"the {directory} folder holds only {_FILES[directory]}"


_DATASET_COLUMNS = ("field", "value")
_FIELDS = ("key", "kind", "priority", "timezone", "description")
"""The fields of `_dataset.tsv`."""
_REQUIRED_FIELDS = ("key", "kind")


def _fields(path: Path, problems: list[Problem]) -> dict[str, str]:
    """The fields that `_dataset.tsv` (at `path`) states, each with a value it may have. Adds
    every problem with them to `problems`."""
    rows, header_problems = read_table(path, _DATASET_COLUMNS, _DATASET_COLUMNS, "")
    problems += header_problems
    if header_problems:
        return {}
    fields: dict[str, str] = {}
    stated: set[str] = set()
    for row in rows:
        field = row.text("field")
        if field and field not in _FIELDS:
            row.problem("field", f"unknown field; the fields are {listed(_FIELDS)}")
        elif field in stated:
            row.problem("field", f"the field {field} appears more than once")
        elif field:
            stated.add(field)
            value = row.text("value") if field in _REQUIRED_FIELDS else row.cells.get("value", "")
            if problem := _field_problem(field, value):
                row.problem("value", problem)
            elif not row.problems:
                fields[field] = value
        problems += row.problems
    problems += [
        Problem(path, None, None, f"the field {field} is missing")
        for field in _REQUIRED_FIELDS
        if field not in stated
    ]
    return fields


def _field_problem(field: str, value: str) -> str | None:
    """What is wrong with `value` as the value of `field`, if anything."""
    if field == "kind" and value and value not in DATASET_KINDS:
        return f"the kind must be {listed(DATASET_KINDS, 'or')}, not {value!r}"
    if field == "priority" and value:
        try:
            int(value)
        except ValueError:
            return f"the priority must be a whole number, not {value!r}"
    if field == "timezone" and value:
        try:
            conf.time_zone(value)
        except ValueError as error:
            return str(error)
    return None


def _dataset(fields: Mapping[str, str]) -> Dataset:
    """The dataset that the checked `fields` of `_dataset.tsv` state."""
    return Dataset(
        key=fields["key"],
        kind=cast(DatasetKind, fields["kind"]),
        priority=int(fields.get("priority") or 0),
        timezone=fields.get("timezone") or None,
        description=fields.get("description", ""),
    )


def _entries(folder: Path) -> list[Path]:
    """The files and folders in `folder`, by name, leaving out hidden ones (such as .gitkeep)."""
    return sorted(path for path in folder.iterdir() if not path.name.startswith("."))


def _unknown(path: Path, holds: str) -> Problem:
    return Problem(path, None, None, f"unknown {'folder' if path.is_dir() else 'file'}; {holds}")


class Row:
    """A line of a file, its cells by column, and the problems met reading them."""

    def __init__(self, file: Path, line: int, cells: Mapping[str, str], time_zone: str) -> None:
        self.file = file
        self.line = line
        self.cells = cells
        self.time_zone = time_zone
        self.problems: list[Problem] = []

    def problem(self, column: str | None, message: str) -> None:
        """Note a problem of the row, in `column` (None for the whole line)."""
        self.problems.append(Problem(self.file, self.line, column, message))

    def text(self, column: str) -> str:
        """The cell of `column`, which a value is required in."""
        cell = self.cells.get(column, "")
        if not cell:
            self.problem(column, "a value is required")
        return cell

    def optional(self, column: str) -> str | None:
        """The cell of `column`, None if it is empty."""
        return self.cells.get(column) or None

    def period(self, start: str, end: str) -> tuple[datetime | None, datetime | None]:
        """The instants of the columns `start` and `end`, which an empty cell leaves open."""
        instants = self._instant(start), self._instant(end)
        if instants[0] is not None and instants[1] is not None and instants[0] >= instants[1]:
            self.problem(
                end,
                f"the period from {self.cells[start]} to {self.cells[end]} is empty: it must end"
                " after it starts",
            )
        return instants

    def _instant(self, column: str) -> datetime | None:
        cell = self.optional(column)
        if cell is None:
            return None
        try:
            return instant(cell, self.time_zone)
        except PeriodError as error:
            self.problem(column, str(error))
            return None

    def values(self, declared: Mapping[str, Attribute[Any]], catalog: Catalog) -> dict[str, Any]:
        """The values of the `declared` attributes or columns, in their Python types."""
        values = {}
        for name, attribute in declared.items():
            cell = self.optional(name)
            if cell is None:
                if not attribute.null:
                    self.problem(name, "a value is required")
                continue
            try:
                values[name] = attribute.to_python(cell, self.time_zone)
            except ValueError as error:
                self.problem(name, str(error))
                continue
            if isinstance(attribute, Code):
                table = attribute.table_code
                if cell not in catalog.code_tables[table].codes:
                    self.problem(name, f"the code table {table} has no code {cell}")
        return values


@dataclass(frozen=True)
class _Layout:
    """What a file of a dataset folder holds."""

    columns: tuple[str, ...]
    """Its columns, in the order a file writes them."""
    required: tuple[str, ...]
    """The columns its header must have: the others may be left out, as null."""
    read: Callable[[Row], Fact]
    """Reads a row into the fact it states."""


_PERIOD = ("valid_from", "valid_to")


def _claims(catalog: Catalog, entity_type: str) -> _Layout:
    if _entity_type(catalog, entity_type).abstract:
        raise LookupError(
            f"{entity_type} is an abstract type, so no entity has it as its own type; claim each"
            " entity in the file of its own type"
        )

    def read(row: Row) -> Fact:
        key, name = row.text("key"), row.text("name")
        return Claim(key, entity_type, name, *row.period("exists_from", "exists_to"))

    columns = ("key", "name", "exists_from", "exists_to")
    return _Layout(columns, columns, read)


def _attributes(catalog: Catalog, entity_type: str) -> _Layout:
    declared = _entity_type(catalog, entity_type).attributes
    if not declared:
        files = [
            f"attribute/{code}.tsv"
            for code in reversed(catalog.lineage(entity_type))
            if catalog.entity_types[code].attributes
        ]
        where = f"; its attributes are in {listed(files)}" if files else ""
        raise LookupError(f"the entity type {entity_type} declares no attributes of its own{where}")

    def read(row: Row) -> Fact:
        key = row.text("key")
        period = row.period(*_PERIOD)
        return AttributeVersion(key, entity_type, row.values(declared, catalog), *period)

    required = ("key", *_PERIOD, *_required(declared))
    return _Layout(("key", *_PERIOD, *declared), required, read)


def _edges(catalog: Catalog, hierarchy: str) -> _Layout:
    if hierarchy not in catalog.hierarchies:
        raise LookupError(f"there is no hierarchy {hierarchy}")

    def read(row: Row) -> Fact:
        child, parent = row.text("child"), row.optional("parent")
        return Edge(hierarchy, child, parent, *row.period(*_PERIOD))

    columns = ("child", "parent", *_PERIOD)
    return _Layout(columns, columns, read)


def _relations(catalog: Catalog, code: str) -> _Layout:
    relation = catalog.relations.get(code)
    if relation is None:
        raise LookupError(f"there is no relation {code}")

    def read(row: Row) -> Fact:
        entities = {name: row.text(name) for name in relation.entities}
        period = row.period(*_PERIOD)
        return RelationVersion(code, entities, row.values(relation.columns, catalog), *period)

    columns = (*relation.entities, *_PERIOD, *relation.columns)
    required = (*relation.entities, *_PERIOD, *_required(relation.columns))
    return _Layout(columns, required, read)


def _aliases(catalog: Catalog, scheme: str) -> _Layout:
    def read(row: Row) -> Fact:
        key, code = row.text("key"), row.text("code")
        return Alias(key, scheme, code, *row.period(*_PERIOD))

    columns = ("key", "code", *_PERIOD)
    return _Layout(columns, columns, read)


def _entity_type(catalog: Catalog, code: str) -> EntityTypeInfo:
    entity_type = catalog.entity_types.get(code)
    if entity_type is None:
        raise LookupError(f"there is no entity type {code}")
    return entity_type


def _required(declared: Mapping[str, Attribute[Any]]) -> list[str]:
    return [name for name, attribute in declared.items() if not attribute.null]


_LAYOUTS: dict[str, Callable[[Catalog, str], _Layout]] = {
    "entity": _claims,
    "attribute": _attributes,
    "hierarchy": _edges,
    "relation": _relations,
    "alias": _aliases,
}
"""The layout of a file in each folder of a dataset folder, from the catalog and the file's
name. Raises `LookupError` saying why the catalog has no such file."""

_FILES = {
    "entity": "<entity type>.tsv files",
    "attribute": "<entity type>.tsv files",
    "hierarchy": "<hierarchy>.tsv files",
    "relation": "<relation>.tsv files",
    "alias": "<scheme>.tsv files",
}
"""What each folder of a dataset folder holds."""


_DATASET_FOLDER = (
    f"a dataset folder holds only _dataset.tsv and the folders {listed(sorted(_LAYOUTS))}"
)


def read_table(
    path: Path, columns: Sequence[str], required: Sequence[str], time_zone: str
) -> tuple[list[Row], list[Problem]]:
    """The rows of the file `path`, each with its cells by column, and the problems of its
    header, which must name only `columns` and every one of `required`. A file whose header has
    a problem gives no rows. A line with more cells than the header is a problem of its row."""
    lines = _lines(path)
    if not lines:
        return [], []
    (header_line, header), *body = lines
    if header is None:
        return [], [Problem(path, header_line, None, _NOT_UTF8)]
    problems = _header_problems(path, header_line, header, columns, required)
    if problems:
        return [], problems
    rows = []
    for number, cells in body:
        row = Row(path, number, dict(zip(header, cells or (), strict=False)), time_zone)
        if cells is None:
            row.problem(None, _NOT_UTF8)
        elif len(cells) > len(header):
            row.problem(
                None, f"the line has {len(cells)} cells, but the header has {len(header)} columns"
            )
        rows.append(row)
    return rows, []


_NOT_UTF8 = "the line is not UTF-8 text"


def _lines(path: Path) -> list[tuple[int, list[str] | None]]:
    """The lines of the file `path` that aren't blank, each with its number and its trimmed
    cells (None if it isn't UTF-8 text). A line may end in CRLF, and the file may start with a
    byte order mark."""
    lines: list[tuple[int, list[str] | None]] = []
    for number, line in enumerate(path.read_bytes().split(b"\n"), start=1):
        try:
            text = line.decode("utf-8-sig" if number == 1 else "utf-8")
        except UnicodeDecodeError:
            lines.append((number, None))
            continue
        cells = [cell.strip() for cell in text.removesuffix("\r").split("\t")]
        if any(cells):
            lines.append((number, cells))
    return lines


def _header_problems(
    path: Path, line: int, header: Sequence[str], columns: Sequence[str], required: Sequence[str]
) -> list[Problem]:
    problems = []
    for number, name in enumerate(header, start=1):
        if not name:
            problems.append(Problem(path, line, None, f"column {number} of the header has no name"))
        elif name not in columns:
            problems.append(
                Problem(
                    path,
                    line,
                    name,
                    f"unknown column; this file's columns are {', '.join(columns)}",
                )
            )
        elif name in header[: number - 1]:
            problems.append(Problem(path, line, name, "the column appears more than once"))
    problems += [
        Problem(path, line, name, "a required column is missing")
        for name in required
        if name not in header
    ]
    return problems
