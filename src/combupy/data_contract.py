"""The data contract: a dataset written as a folder of TSV files, read into its desired state.

    reading = read_folder("data/test.sample")
    plan = sync(reading.desired_state())

A dataset folder holds:

    _dataset.tsv                  field, value: the dataset's key, kind, priority, timezone and
                                  description
    entity/<entity type>.tsv      key, name, exists_from, exists_to: the dataset's claims
    attribute/<entity type>.tsv   key, valid_from, valid_to, then the attributes the entity type
                                  declares itself: versions of them
    hierarchy/<hierarchy>.tsv     child, parent, valid_from, valid_to: edges (no parent: a root)
    relation/<relation>.tsv       its entity columns, valid_from, valid_to, then its other
                                  columns: versions of the relation
    alias/<scheme>.tsv            key, code, valid_from, valid_to: aliases in the scheme

Files hold keys, never ids: a reference column, named after its attribute, holds an entity's key,
and a code column a code. A plain date is the first instant of that local day in the dataset's
time zone (or TIME_ZONE when it has none), a full ISO timestamp is accepted too, and an empty cell
in a `*_from` or `*_to` column is an open end. Any other empty cell is null.

A file is UTF-8 text, one row per line, cells separated by TABs; the first line is its header.
Reading collects every problem it meets, each with its file, line and column, rather than stopping
at the first: a row with a problem is left out, and the rows after it are still read.

Reading needs the project's catalog and settings (see `combupy.setup`), never its database.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from combupy.catalog import Catalog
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
    registry = current()
    problems: list[Problem] = []
    dataset_file = root / "_dataset.tsv"
    fields = {row.cells["field"]: row.cells["value"] for row in _rows(dataset_file, "")}
    dataset = Dataset(
        key=fields["key"],
        kind=_kind(fields["kind"]),
        priority=int(fields.get("priority") or 0),
        timezone=fields.get("timezone") or None,
        description=fields.get("description", ""),
    )
    time_zone = dataset.timezone or registry.settings.TIME_ZONE
    facts: list[Fact] = []
    for directory, read_row in _DIRECTORIES.items():
        for path in sorted((root / directory).glob("*.tsv")):
            reads = read_row(registry.catalog, path.stem)
            for row in _rows(path, time_zone):
                fact = None if row.problems else reads(row)
                problems += row.problems
                if fact is not None and not row.problems:
                    facts.append(fact)
    return FolderReading(root, DesiredState(dataset).with_facts(facts), tuple(problems))


class _Row:
    """A line of a file, its cells by column, and the problems met reading them."""

    def __init__(self, file: Path, line: int, cells: Mapping[str, str], time_zone: str) -> None:
        self.file = file
        self.line = line
        self.cells = cells
        self.time_zone = time_zone
        self.problems: list[Problem] = []

    def problem(self, column: str | None, message: str) -> None:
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


type _RowReader = Callable[[_Row], Fact]
"""Reads a row of a file into the fact it states."""


def _claims(catalog: Catalog, entity_type: str) -> _RowReader:
    def read(row: _Row) -> Fact:
        key, name = row.text("key"), row.text("name")
        return Claim(key, entity_type, name, *row.period("exists_from", "exists_to"))

    return read


def _attributes(catalog: Catalog, entity_type: str) -> _RowReader:
    declared = catalog.entity_types[entity_type].attributes

    def read(row: _Row) -> Fact:
        key = row.text("key")
        period = row.period("valid_from", "valid_to")
        return AttributeVersion(key, entity_type, row.values(declared, catalog), *period)

    return read


def _edges(catalog: Catalog, hierarchy: str) -> _RowReader:
    def read(row: _Row) -> Fact:
        child, parent = row.text("child"), row.optional("parent")
        return Edge(hierarchy, child, parent, *row.period("valid_from", "valid_to"))

    return read


def _relations(catalog: Catalog, code: str) -> _RowReader:
    relation = catalog.relations[code]

    def read(row: _Row) -> Fact:
        entities = {name: row.text(name) for name in relation.entities}
        period = row.period("valid_from", "valid_to")
        return RelationVersion(code, entities, row.values(relation.columns, catalog), *period)

    return read


def _aliases(catalog: Catalog, scheme: str) -> _RowReader:
    def read(row: _Row) -> Fact:
        key, code = row.text("key"), row.text("code")
        return Alias(key, scheme, code, *row.period("valid_from", "valid_to"))

    return read


_DIRECTORIES: dict[str, Callable[[Catalog, str], _RowReader]] = {
    "entity": _claims,
    "attribute": _attributes,
    "hierarchy": _edges,
    "relation": _relations,
    "alias": _aliases,
}
"""How to read a file of each folder of a dataset folder, named after what it states."""


def _rows(path: Path, time_zone: str) -> list[_Row]:
    """The rows of the file `path`, each with its cells by column. A line with more cells than
    the header has columns is a problem of its row."""
    lines = path.read_text().splitlines()
    if not lines:
        return []
    header = [cell.strip() for cell in lines[0].split("\t")]
    rows = []
    for number, line in enumerate(lines[1:], start=2):
        cells = [cell.strip() for cell in line.split("\t")]
        row = _Row(path, number, dict(zip(header, cells, strict=False)), time_zone)
        if len(cells) > len(header):
            row.problem(
                None, f"the line has {len(cells)} cells, but the header has {len(header)} columns"
            )
        rows.append(row)
    return rows


def _kind(value: str) -> DatasetKind:
    assert value in ("curated", "source", "derived")
    return value  # type: ignore[return-value]
