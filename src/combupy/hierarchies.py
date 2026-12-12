"""Reading hierarchies as of an instant: each child's edge, and the tree.

    GeoAdmin.objects.as_of("2019-01-01").edges()   # each child's edge then
    GeoAdmin.objects.as_of("2019-01-01").tree()    # the tree from its roots
    with combupy.as_of("2019-01-01"):
        GeoAdmin.objects.tree("cl.region.nuble")    # the tree under Ñuble

A read looks at one as-of instant: the one `as_of` gave, else the innermost `combupy.as_of`'s,
else now.

Each child's edge at an instant comes from the dataset that ranks first among those with an edge
of the child in force then: the lowest priority number, ties going to the dataset key that sorts
first. A winning root edge makes the child a root, even where a lower-ranked dataset gives it a
parent. An entity with no edge at the instant, and none under it, is not in the hierarchy then.

To add a read (ancestors, descendants), give `HierarchyManager` a method built on `_edges`, the
resolved edges at the instant.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, cast

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from combupy.periods import InstantLike, Period
from combupy.query import _as_of
from combupy.registry import Registry, current

if TYPE_CHECKING:
    from combupy.models import EntityType, Hierarchy


@dataclass(frozen=True)
class ResolvedEdge:
    """A child's edge at an instant, as readers see it."""

    child: EntityType
    parent: EntityType | None
    """None: the child is a root."""
    dataset: str
    """The key of the dataset whose edge it is."""


@dataclass(frozen=True)
class TreeNode:
    """An entity in a tree at an instant."""

    entity: EntityType
    parent: EntityType | None
    """None: the entity is a root, or the start of a tree from an entity that has no parent."""
    depth: int
    """0 at the top of the tree, 1 for its children, and so on."""
    path: tuple[EntityType, ...]
    """The entities from the top of the tree down to this one, both included."""


@dataclass(frozen=True)
class HierarchyManager:
    """`<Hierarchy>.objects`: reads of a hierarchy at an as-of instant."""

    hierarchy: type[Hierarchy]
    instant: InstantLike | None = None
    """None: the innermost `combupy.as_of`'s instant, or now, when a read runs."""

    def as_of(self, instant: InstantLike) -> HierarchyManager:
        """The same hierarchy's reads as of `instant`."""
        return dataclasses.replace(self, instant=instant)

    def edges(self) -> list[ResolvedEdge]:
        """Each child's edge at the instant, ordered by the child's key."""
        registry = current()
        edges = self._edges(registry)
        with registry.engine.connect() as connection:
            rows = connection.execute(sa.select(edges)).all()
            entities = _entities(
                registry, connection, [row.child_id for row in rows] + _ids(rows, "parent_id")
            )
        resolved = [
            ResolvedEdge(
                entities[row.child_id],
                None if row.parent_id is None else entities[row.parent_id],
                row.dataset,
            )
            for row in rows
        ]
        return sorted(resolved, key=lambda edge: edge.child.key)

    def tree(self, start: EntityType | str | None = None) -> list[TreeNode]:
        """The hierarchy at the instant from its roots, or from the entity `start` (an entity or
        a key) down.

        A node comes before its children, and siblings in the order of their keys. The tree from
        an entity holds the entity and everything under it, even if the entity has no edge of
        its own at the instant. It is empty if nothing places the entity in the hierarchy then.
        Raises `LookupError` for a key that names no entity.
        """
        registry = current()
        edges = self._edges(registry)
        with registry.engine.connect() as connection:
            start_id = None if start is None else _entity_id(registry, connection, start)
            rows = connection.execute(sa.select(_tree(registry, edges, start_id))).all()
            entities = _entities(
                registry,
                connection,
                [node for row in rows for node in row.path] + _ids(rows, "parent_id"),
            )
        if start_id is not None and len(rows) == 1 and not rows[0].placed:
            return []
        nodes = [
            TreeNode(
                entity=entities[row.entity_id],
                parent=None if row.parent_id is None else entities[row.parent_id],
                depth=row.depth,
                path=tuple(entities[node] for node in row.path),
            )
            for row in rows
        ]
        return sorted(nodes, key=lambda node: [entity.key for entity in node.path])

    def _instant(self, registry: Registry) -> datetime:
        return registry.instant(self.instant if self.instant is not None else _as_of.get())

    def _edges(self, registry: Registry) -> sa.CTE:
        """Each child's edge at the instant, from the dataset that ranks first."""
        t = registry.tables
        edge = t.hierarchy_edge
        return (
            sa.select(edge.c.child_id, edge.c.parent_id, t.dataset.c.key.label("dataset"))
            .select_from(edge)
            .join(t.dataset, t.dataset.c.id == edge.c.dataset_id)
            .join(t.hierarchy, t.hierarchy.c.id == edge.c.hierarchy_id)
            .where(t.hierarchy.c.code == self.hierarchy._meta.code)
            .where(edge.c.valid.contains(self._instant(registry)))
            .ext(postgresql.distinct_on(edge.c.child_id))
            .order_by(edge.c.child_id, t.dataset.c.priority, t.dataset.c.key.collate("C"))
            .cte("edges")
        )


def _tree(registry: Registry, edges: sa.CTE, start_id: int | None) -> sa.CTE:
    """The nodes under the roots of `edges`, or under the entity `start_id`, with their depths
    and paths (ids). `placed` tells whether a node has an edge of its own."""
    entity = registry.tables.entity
    if start_id is None:
        top = sa.select(
            edges.c.child_id.label("entity_id"),
            edges.c.parent_id,
            sa.literal_column("0", sa.Integer).label("depth"),
            postgresql.array([edges.c.child_id]).label("path"),
            sa.true().label("placed"),
        ).where(edges.c.parent_id.is_(None))
    else:
        top = (
            sa.select(
                entity.c.id.label("entity_id"),
                edges.c.parent_id,
                sa.literal_column("0", sa.Integer).label("depth"),
                postgresql.array([entity.c.id]).label("path"),
                edges.c.child_id.is_not(None).label("placed"),
            )
            .select_from(entity)
            .outerjoin(edges, edges.c.child_id == entity.c.id)
            .where(entity.c.id == start_id)
        )
    tree = top.cte("tree", recursive=True)
    below = (
        sa.select(
            edges.c.child_id,
            edges.c.parent_id,
            tree.c.depth + 1,
            sa.func.array_append(tree.c.path, edges.c.child_id),
            sa.true(),
        )
        .select_from(edges)
        .join(tree, edges.c.parent_id == tree.c.entity_id)
        .where(sa.not_(edges.c.child_id == sa.any_(tree.c.path)))
    )
    return tree.union_all(below)


def _ids(rows: Iterable[sa.Row[tuple[object, ...]]], column: str) -> list[int]:
    return [value for row in rows if (value := getattr(row, column)) is not None]


def _entity_id(registry: Registry, connection: sa.Connection, entity: EntityType | str) -> int:
    if not isinstance(entity, str):
        return entity.id
    t = registry.tables
    found = connection.execute(sa.select(t.entity.c.id).where(t.entity.c.key == entity)).scalar()
    if found is None:
        raise LookupError(f"there is no entity {entity}")
    return int(found)


def _entities(
    registry: Registry, connection: sa.Connection, ids: Iterable[int]
) -> dict[int, EntityType]:
    """The entities with the ids `ids`, each an instance of its own type's class, by id.

    The ids go as one array, so that a large tree stays within PostgreSQL's limit on parameters.
    """
    t = registry.tables
    array = sa.bindparam("ids", sorted(set(ids)), type_=postgresql.ARRAY(sa.BigInteger))
    query = (
        sa.select(
            t.entity.c.id,
            t.entity.c.key,
            t.entity.c.name,
            t.entity.c.lifetime,
            t.entity_type.c.code,
        )
        .join_from(t.entity, t.entity_type)
        .where(t.entity.c.id == sa.any_(array))
    )
    return {
        row.id: cast("type[EntityType]", registry.catalog.entity_types[row.code].declaration)(
            id=row.id, key=row.key, name=row.name, lifetime=Period.from_range(row.lifetime)
        )
        for row in connection.execute(query)
    }
