"""Reading the registry: managers and querysets per entity type, and the `as_of` context.

    Region.objects.as_of("2019-01-01")      # the regions existing then
    with combupy.as_of("2019-01-01"):
        Region.objects.all()                # the same
    Commune.objects.as_of("2019-01-01").by_alias("cl.cut", "16101")   # the commune coded so then

A read looks at one as-of instant: the one it was given, else the innermost `combupy.as_of`'s,
else now. An entity type reads its own entities and those of its subtypes, each as an instance of
its own type's class, ordered by key.

To add a read option (filters, ordering, attributes), give `QuerySet` a method that returns a
clone with the option set, and apply the option in `QuerySet._query`.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

import sqlalchemy as sa

from combupy.periods import InstantLike, Period
from combupy.registry import Registry, current

if TYPE_CHECKING:
    from combupy.models import EntityType

_as_of: ContextVar[InstantLike | None] = ContextVar("combupy.as_of", default=None)


@contextmanager
def as_of(instant: InstantLike) -> Iterator[None]:
    """Make `instant` the as-of instant of every read inside the block that doesn't name one.

    A plain date is the start of that local day in TIME_ZONE.
    """
    token = _as_of.set(instant)
    try:
        yield
    finally:
        _as_of.reset(token)


@dataclass(frozen=True)
class QuerySet[E: EntityType]:
    """Entities of an entity type (subtypes included) at an as-of instant, read when iterated."""

    entity_type: type[E]
    instant: InstantLike | None = None
    """None: now, when the query runs."""
    aliased: tuple[str, str] | None = None
    """(scheme, code): only the entity that this alias meant at the instant."""

    def as_of(self, instant: InstantLike) -> QuerySet[E]:
        """The same entities as of `instant`."""
        return dataclasses.replace(self, instant=instant)

    def by_alias(self, scheme: str, code: str) -> E | None:
        """The entity among these that `code`, in another system's alias `scheme`, meant at the
        as-of instant, or None. A code means one entity at a time, across all datasets."""
        return next(iter(dataclasses.replace(self, aliased=(scheme, code))), None)

    def __iter__(self) -> Iterator[E]:
        return iter(self._fetch(current()))

    def _fetch(self, registry: Registry) -> list[E]:
        catalog = registry.catalog
        with registry.engine.connect() as connection:
            rows = connection.execute(self._query(registry)).all()
        return [
            cast(type[E], catalog.entity_types[row.code].declaration)(
                id=row.id,
                key=row.key,
                name=row.name,
                lifetime=Period.from_range(row.lifetime),
            )
            for row in rows
        ]

    def _query(self, registry: Registry) -> sa.Select[tuple[object, ...]]:
        t = registry.tables
        code = self.entity_type._meta.code
        assert code is not None
        at = registry.instant(self.instant)
        query = (
            sa.select(t.entity.c.id, t.entity.c.key, t.entity.c.name, t.entity.c.lifetime)
            .add_columns(t.entity_type.c.code)
            .join_from(t.entity, t.entity_type)
            .where(t.entity_type.c.code.in_(registry.catalog.subtypes(code)))
            .where(t.entity.c.lifetime.contains(at))
            .order_by(t.entity.c.key.collate("C"))
        )
        if self.aliased is not None:
            alias = t.entity_alias
            scheme, alias_code = self.aliased
            query = query.join(alias, alias.c.entity_id == t.entity.c.id).where(
                alias.c.scheme == scheme, alias.c.code == alias_code, alias.c.valid.contains(at)
            )
        return query


class Manager[E: EntityType]:
    """`<EntityType>.objects`: where reads of an entity type start."""

    def __init__(self, entity_type: type[E]) -> None:
        self.entity_type = entity_type

    def all(self) -> QuerySet[E]:
        """The entities existing at the as-of instant of the innermost `combupy.as_of`, or now."""
        return QuerySet(self.entity_type, _as_of.get())

    def as_of(self, instant: InstantLike) -> QuerySet[E]:
        """The entities existing at `instant`."""
        return QuerySet(self.entity_type, instant)

    def by_alias(self, scheme: str, code: str) -> E | None:
        """The entity that `code`, in the alias `scheme`, means at the as-of instant of the
        innermost `combupy.as_of`, or now; None if it means none of these entities."""
        return self.all().by_alias(scheme, code)
