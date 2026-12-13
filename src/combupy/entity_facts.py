"""Reading one entity's facts from every dataset, marked with the ones readers see: the read
model behind `combupy show`.

    facts = entity_facts("cl.site.s", "2019-01-01")
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, cast

import sqlalchemy as sa

from combupy.facts import Alias, AttributeVersion, Claim, Dataset, Edge, Fact, facts_of
from combupy.models import EntityType
from combupy.periods import InstantLike, Period
from combupy.query import _as_of, _dataset_columns, _rank
from combupy.registry import Registry, current
from combupy.state import rank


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


def entity_facts(key: str, instant: InstantLike | None = None) -> EntityFacts:
    """The entity `key` and every dataset's facts about it, at `instant` (default: the innermost
    `combupy.as_of`'s instant, or now).

    Raises `LookupError` for a key that names no entity.
    """
    registry = current()
    at = registry.instant(instant if instant is not None else _as_of.get())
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
        .where(t.entity.c.key == key)
    )
    with registry.engine.connect() as connection:
        row = connection.execute(query).one_or_none()
    if row is None:
        raise LookupError(f"there is no entity {key}")
    lifetime = Period.from_range(row.lifetime)
    entity = cast(type[EntityType], registry.catalog.entity_types[row.code].declaration)(
        id=row.id, key=row.key, name=row.name, lifetime=lifetime
    )
    exists = _holds(lifetime, at)
    claims = tuple(
        DatasetVersion(dataset, claim, seen=exists and place == 0)
        for place, (dataset, claim) in enumerate(entity.claims())
    )
    return EntityFacts(
        row.key,
        row.code,
        row.name,
        lifetime,
        at,
        exists,
        claims=claims,
        attributes=_marked(entity.attribute_versions(), at, exists),
        edges=_marked(_edges_of(registry, entity), at, exists),
        aliases=_marked(_aliases_of(registry, entity), at, exists),
    )


def _edges_of(registry: Registry, entity: EntityType) -> list[tuple[Dataset, Edge]]:
    """Every dataset's edges of `entity` as a child, each with its dataset."""
    t = registry.tables
    edge = t.hierarchy_edge
    parent = t.entity.alias("parent")
    query = (
        sa.select(*_dataset_columns(registry), t.hierarchy.c.code, parent.c.key, edge.c.valid)
        .select_from(edge)
        .join(t.dataset, t.dataset.c.id == edge.c.dataset_id)
        .join(t.hierarchy, t.hierarchy.c.id == edge.c.hierarchy_id)
        .outerjoin(parent, parent.c.id == edge.c.parent_id)
        .where(edge.c.child_id == entity.id)
        .order_by(
            t.hierarchy.c.code.collate("C"),
            sa.func.lower(edge.c.valid).nulls_first(),
            *_rank(registry),
        )
    )
    with registry.engine.connect() as connection:
        rows = connection.execute(query).all()
    edges = []
    for *dataset, hierarchy, parent_key, valid in rows:
        period = Period.from_range(valid)
        edges.append(
            (Dataset(*dataset), Edge(hierarchy, entity.key, parent_key, period.start, period.end))
        )
    return edges


def _aliases_of(registry: Registry, entity: EntityType) -> list[tuple[Dataset, Alias]]:
    """Every dataset's aliases of `entity`, each with its dataset."""
    t = registry.tables
    alias = t.entity_alias
    query = (
        sa.select(*_dataset_columns(registry), alias.c.scheme, alias.c.code, alias.c.valid)
        .join_from(alias, t.dataset)
        .where(alias.c.entity_id == entity.id)
        .order_by(
            alias.c.scheme.collate("C"),
            alias.c.code.collate("C"),
            sa.func.lower(alias.c.valid).nulls_first(),
            *_rank(registry),
        )
    )
    with registry.engine.connect() as connection:
        rows = connection.execute(query).all()
    aliases = []
    for *dataset, scheme, code, valid in rows:
        period = Period.from_range(valid)
        aliases.append(
            (Dataset(*dataset), Alias(entity.key, scheme, code, period.start, period.end))
        )
    return aliases


def _marked[F: Fact](
    versions: list[tuple[Dataset, F]], at: datetime, exists: bool
) -> tuple[DatasetVersion[F], ...]:
    """`versions`, each marked as seen if it is in force at `at` and its dataset ranks first
    among the datasets with a version of the same fact in force then."""
    winners: dict[tuple[object, ...], int] = {}
    for index, (dataset, fact) in enumerate(versions):
        best = winners.get(fact.identity)
        if _holds(fact.period, at) and (best is None or rank(dataset) < rank(versions[best][0])):
            winners[fact.identity] = index
    return tuple(
        DatasetVersion(dataset, fact, seen=exists and winners.get(fact.identity) == index)
        for index, (dataset, fact) in enumerate(versions)
    )


def _holds(period: Period, at: datetime) -> bool:
    """Whether the instant `at` lies within `period`."""
    return (period.start is None or period.start <= at) and (period.end is None or at < period.end)
