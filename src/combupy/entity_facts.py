"""One entity's facts from every dataset, each marked with whether readers see it at an as-of
instant: the read model behind `combupy show` and the HTTP API's claims and attribute versions::

    facts = entity_facts("cl.site.s", "2019-01-01")
    [(stated.dataset.key, stated.version.attributes, stated.seen) for stated in facts.attributes]
    with combupy.as_of("2019-01-01"):
        entity_facts("cl.site.s").edges
    entity_facts(7, "2019-01-01")           # the entity whose id is 7

It reads the entity by key or by id whether it exists at the instant or not, and lists every
version each dataset states. A version is seen when a reader at the instant gets it, by the rules
the other reads follow (see `combupy.query` and `combupy.hierarchies`):

- the claim of the dataset that ranks first (the lowest priority number, ties going to the
  dataset key that sorts first) names the entity, whatever the instant;
- of each entity type's attribute versions, and of each hierarchy's edges, readers see the version
  in force of the dataset that ranks first among those with one in force;
- readers see every alias in force, as a code means one entity at a time across all datasets;
- when the entity doesn't exist at the instant, readers see none of its facts.

To add a kind of fact (relations): give `EntityFacts` a field for it, a tuple of `DatasetVersion`
with `metadata=facts_of(<class>)`, read every dataset's versions about the entity, and mark them.
`_marked` keeps one dataset's version of each fact; relations have no priority, so readers see
every version in force, and they need marking without ranks. `combupy show` prints every field
so declared: as JSON objects of the fact's fields, and as text through
`combupy.cli.commands.show.DESCRIPTIONS`.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, cast

import sqlalchemy as sa

from combupy.facts import Alias, AttributeVersion, Claim, Dataset, Edge, Fact, facts_of
from combupy.models import EntityType
from combupy.periods import InstantLike, Period
from combupy.query import current_instant
from combupy.registry import current
from combupy.schema.tables import is_id
from combupy.state import rank
from combupy.sync.aliases import AliasTable
from combupy.sync.edges import EdgeTable


@dataclass(frozen=True)
class DatasetVersion[F]:
    """One dataset's version of a fact, and whether readers see it at the as-of instant."""

    dataset: Dataset
    version: F
    seen: bool


@dataclass(frozen=True)
class EntityFacts:
    """An entity, and every dataset's facts about it."""

    key: str
    type: str
    """The entity type's code."""
    name: str
    lifetime: Period
    instant: datetime
    """The as-of instant."""
    exists: bool
    """Whether the entity exists at the instant. Readers see none of its facts when it doesn't."""
    claims: tuple[DatasetVersion[Claim], ...] = field(default=(), metadata=facts_of(Claim))
    """Every dataset's claim, the one that names the entity first."""
    attributes: tuple[DatasetVersion[AttributeVersion], ...] = field(
        default=(), metadata=facts_of(AttributeVersion)
    )
    """Every dataset's attribute versions: type by type of the entity's lineage (the root type
    first), then by start, then in the order datasets win."""
    edges: tuple[DatasetVersion[Edge], ...] = field(default=(), metadata=facts_of(Edge))
    """Every dataset's edges of the entity as a child: hierarchy by hierarchy (by code), then by
    start, then in the order datasets win."""
    aliases: tuple[DatasetVersion[Alias], ...] = field(default=(), metadata=facts_of(Alias))
    """Every dataset's aliases of the entity: by scheme, then code, then start. A code means one
    entity at a time across all datasets, so readers see every alias in force."""

    def facts(self) -> dict[str, tuple[DatasetVersion[Any], ...]]:
        """The versions of each kind of fact, by the name of its field."""
        return {f.name: getattr(self, f.name) for f in dataclasses.fields(self) if f.metadata}


def entity_facts(entity: str | int, instant: InstantLike | None = None) -> EntityFacts:
    """The entity `entity`, given by its key or its numeric id, and every dataset's facts about
    it, at `instant` (default: the innermost `combupy.as_of`'s instant, or now).

    Raises `LookupError` for a key or an id that names no entity.
    """
    registry = current()
    at = registry.instant(current_instant(instant))
    t = registry.tables
    query = (
        sa.select(
            t.entity.c.id,
            t.entity.c.key,
            t.entity.c.name,
            t.entity.c.lifetime,
            t.entity_type.c.code,
        )
        .join_from(t.entity, t.entity_type)
        .where(
            is_id(t.entity.c.id, entity) if isinstance(entity, int) else t.entity.c.key == entity
        )
    )
    with registry.engine.connect() as connection:
        row = connection.execute(query).one_or_none()
        if row is None:
            raise LookupError(f"there is no entity {entity}")
        lifetime = Period.from_range(row.lifetime)
        found = cast(type[EntityType], registry.catalog.entity_types[row.code].declaration)(
            id=row.id, key=row.key, name=row.name, lifetime=lifetime
        )
        datasets = {
            dataset.key: dataset
            for dataset in (
                Dataset(*columns) for columns in connection.execute(sa.select(*t.dataset_columns()))
            )
        }
        edges = _ordered(EdgeTable(connection, t).load(about=row.key), datasets)
        aliases = _ordered(AliasTable(connection, t).load(about=row.key), datasets)
    exists = at in lifetime
    claims = tuple(
        DatasetVersion(dataset, claim, seen=exists and place == 0)
        for place, (dataset, claim) in enumerate(found.claims())
    )
    return EntityFacts(
        row.key,
        row.code,
        row.name,
        lifetime,
        at,
        exists,
        claims=claims,
        attributes=_marked(found.attribute_versions(), at, exists),
        edges=_marked(edges, at, exists),
        aliases=_marked(aliases, at, exists),
    )


_EARLIEST = datetime.min.replace(tzinfo=UTC)


def _ordered[F: Fact](
    versions: Iterable[tuple[str, F]], datasets: Mapping[str, Dataset]
) -> list[tuple[Dataset, F]]:
    """Each version with its dataset (`versions` name it by key): fact by fact, then by start (an
    open start first), then in the order datasets win."""
    return sorted(
        ((datasets[key], fact) for key, fact in versions),
        key=lambda pair: (
            tuple(str(part) for part in pair[1].identity),
            pair[1].period.start is not None,
            pair[1].period.start or _EARLIEST,
            rank(pair[0]),
        ),
    )


def _marked[F: Fact](
    versions: list[tuple[Dataset, F]], at: datetime, exists: bool
) -> tuple[DatasetVersion[F], ...]:
    """`versions`, each marked as seen if the entity exists at `at`, the version is in force
    then, and its dataset ranks first among those with a version of the same fact in force."""
    winners: dict[tuple[object, ...], int] = {}
    for index, (dataset, fact) in enumerate(versions):
        best = winners.get(fact.identity)
        if at in fact.period and (best is None or rank(dataset) < rank(versions[best][0])):
            winners[fact.identity] = index
    return tuple(
        DatasetVersion(dataset, fact, seen=exists and winners.get(fact.identity) == index)
        for index, (dataset, fact) in enumerate(versions)
    )
