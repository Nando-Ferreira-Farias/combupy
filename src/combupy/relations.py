"""Reading relations as of an instant: every dataset's versions in force, each with its dataset::

    Supply.objects.as_of("2019-01-01")      # every dataset's supplies then
    with combupy.as_of("2019-01-01"):
        Supply.objects.all()                # the same

A read looks at one as-of instant: the one `as_of` gave, else the innermost `combupy.as_of`'s,
else now.

Relations have no automatic priority: a read gives every dataset's version in force at the
instant, so where datasets state a relation between the same entities, it gives each of their
versions, and readers choose between them. Each version is an instance of the relation's class:
its entity columns hold the entities' keys, its `Code` columns their codes, and its other columns
their values, with its `dataset` and validity `period`. Versions come ordered by their entities'
keys, then in the order datasets win (the lowest priority number first, ties going to the dataset
key that sorts first).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

import sqlalchemy as sa

from combupy.facts import Dataset
from combupy.periods import InstantLike, Period
from combupy.query import current_instant
from combupy.registry import Registry, current

if TYPE_CHECKING:
    from combupy.models import Relation


@dataclass(frozen=True)
class RelationQuerySet[R: Relation]:
    """Every dataset's versions of a relation in force at an as-of instant, read when iterated."""

    relation: type[R]
    instant: InstantLike | None = None
    """None: now, when the query runs."""
    entity: int | None = None
    """The id of an entity: only the versions that name it in one of their entity columns."""

    def as_of(self, instant: InstantLike) -> RelationQuerySet[R]:
        """The versions in force at `instant`."""
        return dataclasses.replace(self, instant=instant)

    def naming(self, entity: int) -> RelationQuerySet[R]:
        """The versions among these that name the entity whose id is `entity`, in any of their
        entity columns."""
        return dataclasses.replace(self, entity=entity)

    def __iter__(self) -> Iterator[R]:
        return iter(self._fetch(current()))

    def _fetch(self, registry: Registry) -> list[R]:
        code = self.relation._meta.code
        assert code is not None, "Relation itself has no versions to read"
        t = registry.tables
        table = t.relations[code]
        info = registry.catalog.relations[code]
        names = [*info.entities, *info.columns]
        entities = [t.relation_value(code, name) for name in info.entities]
        query = (
            sa.select(*t.dataset_columns(), table.c.valid)
            .add_columns(*entities, *[t.relation_value(code, name) for name in info.columns])
            .join_from(table, t.dataset)
            .where(table.c.valid.contains(registry.instant(self.instant)))
            .order_by(*[key.collate("C") for key in entities], *t.dataset_rank())
        )
        if self.entity is not None:
            ids = [table.c[column.column] for column in info.entities.values()]
            query = query.where(sa.or_(*[id == self.entity for id in ids]))
        with registry.engine.connect() as connection:
            rows = connection.execute(query).all()
        declaration = cast(type[R], info.declaration)
        return [
            declaration(
                dataset=Dataset(*row[:5]),
                period=Period.from_range(row[5]),
                **dict(zip(names, row[6:], strict=True)),
            )
            for row in rows
        ]


class RelationManager[R: Relation]:
    """`<Relation>.objects`: where reads of a relation start."""

    def __init__(self, relation: type[R]) -> None:
        self.relation = relation

    def all(self) -> RelationQuerySet[R]:
        """Every dataset's versions in force at the as-of instant of the innermost
        `combupy.as_of`, or now."""
        return RelationQuerySet(self.relation, current_instant())

    def as_of(self, instant: InstantLike) -> RelationQuerySet[R]:
        """Every dataset's versions in force at `instant`."""
        return RelationQuerySet(self.relation, instant)


def relation(code: str) -> RelationManager[Relation]:
    """The manager of the relation `code`, as `<Relation>.objects` is its class's: where reads of
    the relation start when only its code is at hand, such as `relation("supply").as_of(...)`.

    Raises `LookupError` for a code the catalog doesn't have.
    """
    catalog = current().catalog
    if code not in catalog.relations:
        raise LookupError(f"there is no relation {code}")
    return RelationManager(cast(type["Relation"], catalog.relations[code].declaration))
