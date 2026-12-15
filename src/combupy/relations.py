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

`relation` starts a read from a relation's code. A read keeps the versions that name an entity,
given by its id, with `naming`, and is read in pages with a slice and `after`, which goes on
after a version's `position` in the order::

    relation("supply").as_of("2019-01-01")  # as Supply.objects.as_of("2019-01-01")
    page = Supply.objects.all().naming(site.id)[:100]           # the first 100 naming site
    Supply.objects.all().naming(site.id).after(position(page[-1]))[:100]   # the next 100

To add a read option, give `RelationQuerySet` a field and a method that returns a clone with the
field set, and apply the option in `RelationQuerySet._fetch`.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

import sqlalchemy as sa

from combupy.facts import Dataset
from combupy.periods import InstantLike, Period
from combupy.query import current_instant, slice_bounds
from combupy.registry import Registry, current
from combupy.text import listed

if TYPE_CHECKING:
    from combupy.catalog import RelationInfo
    from combupy.models import Relation

type Position = tuple[str | int, ...]
"""Where a version stands in the order of its relation's reads: the keys of the entities in its
entity columns, in the relation's order, then its dataset's priority and key (see `position`)."""


@dataclass(frozen=True)
class RelationQuerySet[R: Relation]:
    """Every dataset's versions of a relation in force at an as-of instant, read when iterated."""

    relation: type[R]
    instant: InstantLike | None = None
    """None: now, when the query runs."""
    entity: int | None = None
    """The id of an entity: only the versions that name it in one of their entity columns."""
    following: Position | None = None
    """Only the versions after this position in the order."""

    def as_of(self, instant: InstantLike) -> RelationQuerySet[R]:
        """The versions in force at `instant`."""
        return dataclasses.replace(self, instant=instant)

    def naming(self, entity: int) -> RelationQuerySet[R]:
        """The versions among these that name the entity whose id is `entity`, in any of their
        entity columns."""
        return dataclasses.replace(self, entity=entity)

    def after(self, position: Sequence[str | int]) -> RelationQuerySet[R]:
        """The versions among these that come after `position` in the order, such as the
        `position` of the last version of a page, for the next page.

        Raises ValueError for a position that isn't one of a version of the relation.
        """
        info = _info(self.relation)
        kinds = [*[str] * len(info.entities), int, str]
        if len(position) != len(kinds) or any(
            type(value) is not kind for value, kind in zip(position, kinds, strict=False)
        ):
            raise ValueError(
                f"{tuple(position)!r} is not a position of a {info.code} version: give the keys"
                f" of its {listed(list(info.entities))}, then its dataset's priority and key"
            )
        return dataclasses.replace(self, following=tuple(position))

    def __iter__(self) -> Iterator[R]:
        return iter(self._fetch(current()))

    def __getitem__(self, index: slice) -> list[R]:
        """The versions of the slice `index` of these, such as `[:100]` for the first 100, read
        without the rest. Its bounds can't be negative, and it takes no step."""
        return self._fetch(current(), *slice_bounds(index))

    def _fetch(self, registry: Registry, offset: int = 0, limit: int | None = None) -> list[R]:
        t = registry.tables
        info = _info(self.relation)
        code = info.code
        table = t.relations[code]
        names = [*info.entities, *info.columns]
        entities = [t.relation_value(code, name) for name in info.entities]
        order: list[sa.ColumnElement[Any]] = [
            *[key.collate("C") for key in entities],
            *t.dataset_rank(),
        ]
        query = (
            sa.select(*t.dataset_columns(), table.c.valid)
            .add_columns(*entities, *[t.relation_value(code, name) for name in info.columns])
            .join_from(table, t.dataset)
            .where(table.c.valid.contains(registry.instant(self.instant)))
            .order_by(*order)
        )
        if self.entity is not None:
            ids = [table.c[column.column] for column in info.entities.values()]
            query = query.where(sa.or_(*[id == self.entity for id in ids]))
        if self.following is not None:
            query = query.where(sa.tuple_(*order) > sa.tuple_(*map(sa.literal, self.following)))
        with registry.engine.connect() as connection:
            rows = connection.execute(query.offset(offset or None).limit(limit)).all()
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


def position(version: Relation) -> Position:
    """Where `version` stands in the order of its relation's reads: the keys of the entities in
    its entity columns, in the relation's order, then its dataset's priority and key. A read
    `after` it goes on with the versions that follow it."""
    info = _info(type(version))
    keys = [getattr(version, name) for name in info.entities]
    return (*keys, version.dataset.priority, version.dataset.key)


def _info(relation: type[Relation]) -> RelationInfo:
    """The catalog's information about `relation`."""
    code = relation._meta.code
    assert code is not None, "Relation itself has no versions to read"
    return current().catalog.relations[code]
