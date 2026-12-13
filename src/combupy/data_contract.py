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
in a `*_from` or `*_to` column is an open end.

Reading needs the project's catalog and settings (see `combupy.setup`), never its database.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from combupy.facts import (
    Alias,
    AttributeVersion,
    Claim,
    Dataset,
    DatasetKind,
    DesiredState,
    Edge,
    RelationVersion,
)
from combupy.periods import instant
from combupy.registry import current


@dataclass(frozen=True)
class FolderReading:
    """What reading a dataset folder found."""

    folder: Path
    state: DesiredState | None

    def desired_state(self) -> DesiredState:
        """The folder's desired state."""
        assert self.state is not None
        return self.state


def read_folder(folder: str | os.PathLike[str]) -> FolderReading:
    """Read the dataset folder `folder` with the current registry's catalog and TIME_ZONE."""
    root = Path(folder)
    fields = dict(_rows(root / "_dataset.tsv")[1:])
    dataset = Dataset(
        key=fields["key"],
        kind=_kind(fields["kind"]),
        priority=int(fields.get("priority") or 0),
        timezone=fields.get("timezone") or None,
        description=fields.get("description", ""),
    )
    registry = current()
    time_zone = dataset.timezone or registry.settings.TIME_ZONE
    claims = []
    for path in sorted((root / "entity").glob("*.tsv")):
        header, *rows = _rows(path)
        for cells in rows:
            row = dict(zip(header, cells, strict=False))
            claims.append(
                Claim(
                    row["key"],
                    path.stem,
                    row["name"],
                    _instant(row["exists_from"], time_zone),
                    _instant(row["exists_to"], time_zone),
                )
            )
    attributes = []
    for path in sorted((root / "attribute").glob("*.tsv")):
        declared = registry.catalog.entity_types[path.stem].attributes
        header, *rows = _rows(path)
        for cells in rows:
            row = dict(zip(header, cells, strict=False))
            attributes.append(
                AttributeVersion(
                    row["key"],
                    path.stem,
                    {
                        name: attribute.to_python(row[name], time_zone)
                        for name, attribute in declared.items()
                        if row.get(name)
                    },
                    _instant(row["valid_from"], time_zone),
                    _instant(row["valid_to"], time_zone),
                )
            )
    edges = []
    for path in sorted((root / "hierarchy").glob("*.tsv")):
        header, *rows = _rows(path)
        for cells in rows:
            row = dict(zip(header, cells, strict=False))
            edges.append(
                Edge(
                    path.stem,
                    row["child"],
                    row["parent"] or None,
                    _instant(row["valid_from"], time_zone),
                    _instant(row["valid_to"], time_zone),
                )
            )
    relations = []
    for path in sorted((root / "relation").glob("*.tsv")):
        relation = registry.catalog.relations[path.stem]
        header, *rows = _rows(path)
        for cells in rows:
            row = dict(zip(header, cells, strict=False))
            relations.append(
                RelationVersion(
                    path.stem,
                    {name: row[name] for name in relation.entities},
                    {
                        name: column.to_python(row[name], time_zone)
                        for name, column in relation.columns.items()
                        if row.get(name)
                    },
                    _instant(row["valid_from"], time_zone),
                    _instant(row["valid_to"], time_zone),
                )
            )
    aliases = []
    for path in sorted((root / "alias").glob("*.tsv")):
        header, *rows = _rows(path)
        for cells in rows:
            row = dict(zip(header, cells, strict=False))
            aliases.append(
                Alias(
                    row["key"],
                    path.stem,
                    row["code"],
                    _instant(row["valid_from"], time_zone),
                    _instant(row["valid_to"], time_zone),
                )
            )
    return FolderReading(
        root,
        DesiredState(
            dataset,
            claims=tuple(claims),
            attributes=tuple(attributes),
            edges=tuple(edges),
            relations=tuple(relations),
            aliases=tuple(aliases),
        ),
    )


def _kind(value: str) -> DatasetKind:
    assert value in ("curated", "source", "derived")
    return value  # type: ignore[return-value]


def _rows(path: Path) -> list[list[str]]:
    return [line.split("\t") for line in path.read_text().splitlines()]


def _instant(cell: str, time_zone: str) -> datetime | None:
    return instant(cell, time_zone) if cell else None
