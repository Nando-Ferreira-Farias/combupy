"""Reading hierarchies as of an instant: each child's edge, the tree, ancestors and descendants::

    GeoAdmin.objects.as_of("2019-01-01").edges()   # each child's edge then
    GeoAdmin.objects.as_of("2019-01-01").tree()    # the tree from its roots
    with combupy.as_of("2019-01-01"):
        GeoAdmin.objects.tree("cl.region.nuble")            # the tree under Ñuble
        GeoAdmin.objects.descendants("cl.region.nuble")     # the same, without Ñuble
        GeoAdmin.objects.ancestors("cl.site.s")             # Chillán at depth 1, then up
        GeoAdmin.objects.ancestor("cl.site.s", Region)      # Ñuble, whatever its depth
        GeoAdmin.objects.nearest_ancestor("cl.site.s", Region)   # Ñuble, at depth 3

`hierarchy` starts the same reads from a hierarchy's code, and the reads take an entity, its key
or its numeric id, and an entity type as a class or a code::

    hierarchy("geo_admin").as_of("2019-01-01").ancestor(7, "region")   # as GeoAdmin.objects

A read looks at one as-of instant: the one `as_of` gave, else the innermost `combupy.as_of`'s,
else now.

Each child's edge at an instant comes from the dataset that ranks first among those with an edge
of the child in force then: the lowest priority number, ties going to the dataset key that sorts
first. A winning root edge makes the child a root, even where a lower-ranked dataset gives it a
parent. An entity with no edge at the instant, and none under it, is not in the hierarchy then.

To add a read, give `HierarchyManager` a method built on `_edges`, the resolved edges at the
instant. `descendant_ids` gives the entities under one as a statement to put inside another,
as the `under` selectors of time-series queries do.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, cast, overload

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from combupy.periods import InstantLike, Period
from combupy.query import current_instant
from combupy.registry import Registry, current
from combupy.schema.tables import is_id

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


MAX_ANCESTOR_DEPTH = 100
"""How far up reads of ancestors go: the deepest ancestor they find is at this depth."""


@dataclass(frozen=True)
class Ancestor:
    """An entity above another in a hierarchy at an instant."""

    entity: EntityType
    depth: int
    """1 for the parent, 2 for the grandparent, and so on."""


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

    def tree(self, start: EntityType | str | int | None = None) -> list[TreeNode]:
        """The hierarchy at the instant from its roots, or from the entity `start` (an entity, its
        key or its id) down.

        A node comes before its children, and siblings in the order of their keys. The tree from
        an entity holds the entity and everything under it, even if the entity has no edge of
        its own at the instant. It is empty if nothing places the entity in the hierarchy then.
        Raises `LookupError` for a key or an id that names no entity.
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

    def descendants(self, entity: EntityType | str | int) -> list[TreeNode]:
        """The entities under `entity` (an entity, its key or its id) at the instant, in the order
        of its tree: each with its depth below it (1 for its children) and its path from it.

        Raises `LookupError` for a key or an id that names no entity.
        """
        return self.tree(entity)[1:]

    def ancestors(self, entity: EntityType | str | int) -> list[Ancestor]:
        """The entities above `entity` (an entity, its key or its id) at the instant, nearest
        first: its parent at depth 1, its grandparent at depth 2, and so on up to
        `MAX_ANCESTOR_DEPTH`.

        Empty if the entity has no parent then. Raises `LookupError` for a key or an id that
        names no entity.
        """
        registry = current()
        edges = self._edges(registry)
        with registry.engine.connect() as connection:
            start_id = _entity_id(registry, connection, entity)
            above = _ancestors(edges, start_id)
            rows = connection.execute(sa.select(above).order_by(above.c.depth)).all()
            entities = _entities(registry, connection, [row.entity_id for row in rows])
        return [Ancestor(entities[row.entity_id], row.depth) for row in rows]

    @overload
    def ancestor[E: EntityType](
        self, entity: EntityType | str | int, entity_type: type[E]
    ) -> E | None: ...
    @overload
    def ancestor(self, entity: EntityType | str | int, entity_type: str) -> EntityType | None: ...
    def ancestor(
        self, entity: EntityType | str | int, entity_type: type[EntityType] | str
    ) -> EntityType | None:
        """The nearest entity above `entity` (an entity, its key or its id) at the instant whose
        type is `entity_type` (a class or a code) or a subtype of it, whatever its depth; None if
        there is none.

        Ask for an ancestor by its type, never by its depth: inserting a level in the hierarchy
        changes depths, but not the answer. Raises `LookupError` for a key, an id or a code that
        names nothing.
        """
        nearest = self.nearest_ancestor(entity, entity_type)
        return None if nearest is None else nearest.entity

    def nearest_ancestor(
        self, entity: EntityType | str | int, entity_type: type[EntityType] | str
    ) -> Ancestor | None:
        """What `ancestor` reads, with its depth above `entity`: the nearest entity above it at
        the instant whose type is `entity_type` (a class or a code) or a subtype of it; None if
        there is none.

        Raises `LookupError` for a key, an id or a code that names nothing.
        """
        code = entity_type if isinstance(entity_type, str) else entity_type._meta.code
        catalog = current().catalog
        if code is None or code not in catalog.entity_types:
            raise LookupError(f"there is no entity type {code}")
        codes = catalog.subtypes(code)
        return next((a for a in self.ancestors(entity) if type(a.entity)._meta.code in codes), None)

    def _instant(self, registry: Registry) -> datetime:
        return registry.instant(current_instant(self.instant))

    def _edges(self, registry: Registry) -> sa.CTE:
        """Each child's edge at the instant, from the dataset that ranks first."""
        return _edges_at(registry, str(self.hierarchy._meta.code), self._instant(registry))


def hierarchy(code: str) -> HierarchyManager:
    """The manager of the hierarchy `code`, as `<Hierarchy>.objects` is its class's: where reads
    of the hierarchy start when only its code is at hand, such as `hierarchy("geo_admin").tree()`.

    Raises `LookupError` for a code the catalog doesn't have.
    """
    hierarchies = current().catalog.hierarchies
    if code not in hierarchies:
        raise LookupError(f"there is no hierarchy {code}")
    return HierarchyManager(cast("type[Hierarchy]", hierarchies[code].declaration))


def descendant_ids(
    registry: Registry,
    hierarchy: str,
    start: int | sa.ColumnElement[Any],
    instant: datetime | sa.ColumnElement[Any],
    *,
    name: str,
) -> sa.Select[tuple[int]]:
    """The ids of the entities under the entity `start` (its id, or an expression of it) in
    the hierarchy `hierarchy` (a code) at `instant`, as the reads give them: a statement to put
    inside another one. `start` itself is not one of them.

    The statement's common table expressions are named after `name`, which must be unique among
    those of the statement it goes in. A hierarchy or an entity that doesn't exist has nothing
    under it.
    """
    edges = _edges_at(registry, hierarchy, instant, name=f"{name}_edges")
    tree = _tree(registry, edges, start, name=f"{name}_tree")
    return sa.select(tree.c.entity_id).where(tree.c.depth > 0)


def _edges_at(
    registry: Registry,
    hierarchy: str,
    instant: datetime | sa.ColumnElement[Any],
    name: str = "edges",
) -> sa.CTE:
    """Each child's edge in the hierarchy `hierarchy` (a code) at `instant`, from the dataset
    that ranks first, as a common table expression named `name`."""
    t = registry.tables
    edge = t.hierarchy_edge
    return (
        sa.select(edge.c.child_id, edge.c.parent_id, t.dataset.c.key.label("dataset"))
        .select_from(edge)
        .join(t.dataset, t.dataset.c.id == edge.c.dataset_id)
        .join(t.hierarchy, t.hierarchy.c.id == edge.c.hierarchy_id)
        .where(t.hierarchy.c.code == hierarchy)
        .where(edge.c.valid.contains(instant))
        .ext(postgresql.distinct_on(edge.c.child_id))
        .order_by(edge.c.child_id, *t.dataset_rank())
        .cte(name)
    )


def _tree(
    registry: Registry,
    edges: sa.CTE,
    start_id: int | sa.ColumnElement[Any] | None,
    name: str = "tree",
) -> sa.CTE:
    """The nodes under the roots of `edges`, or under the entity `start_id`, with their depths
    and paths (ids), as a recursive common table expression named `name`. `placed` tells whether
    a node has an edge of its own."""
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
    tree = top.cte(name, recursive=True)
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


def _ancestors(edges: sa.CTE, start_id: int) -> sa.CTE:
    """The entities above the entity `start_id` in `edges`, with their depths, up to
    `MAX_ANCESTOR_DEPTH`."""
    parent = (
        sa.select(
            edges.c.parent_id.label("entity_id"), sa.literal_column("1", sa.Integer).label("depth")
        )
        .where(edges.c.child_id == start_id, edges.c.parent_id.is_not(None))
        .cte("ancestors", recursive=True)
    )
    above = (
        sa.select(edges.c.parent_id, parent.c.depth + 1)
        .select_from(edges)
        .join(parent, edges.c.child_id == parent.c.entity_id)
        .where(edges.c.parent_id.is_not(None), parent.c.depth < MAX_ANCESTOR_DEPTH)
    )
    return parent.union_all(above)


def _ids(rows: Iterable[sa.Row[tuple[object, ...]]], column: str) -> list[int]:
    return [value for row in rows if (value := getattr(row, column)) is not None]


def _entity_id(
    registry: Registry, connection: sa.Connection, entity: EntityType | str | int
) -> int:
    if not isinstance(entity, str | int):
        return entity.id
    t = registry.tables
    named = t.entity.c.key == entity if isinstance(entity, str) else is_id(t.entity.c.id, entity)
    found = connection.execute(sa.select(t.entity.c.id).where(named)).scalar()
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
