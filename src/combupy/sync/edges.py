"""How edges are stored: one row per version, with the hierarchy and the entities by id.

A root edge has no parent. The table's exclusion constraint keeps a dataset's edges of one child
in one hierarchy from overlapping: one parent at a time.
"""

from __future__ import annotations

from collections.abc import Iterator
from functools import cached_property

import sqlalchemy as sa

from combupy.facts import Edge
from combupy.periods import Period
from combupy.sync.fact_table import FactTable, Ids


class EdgeTable(FactTable[Edge]):
    fact = Edge

    @property
    def table(self) -> sa.Table:
        return self.tables.hierarchy_edge

    @cached_property
    def hierarchy_ids(self) -> dict[str, int]:
        """Every hierarchy's id by code."""
        hierarchy = self.tables.hierarchy
        rows = self.connection.execute(sa.select(hierarchy.c.code, hierarchy.c.id))
        return {code: id for code, id in rows}

    def load(self, about: str | None = None) -> Iterator[tuple[str, Edge]]:
        """Every dataset's edges, each with its dataset's key; only the edges of the child `about`
        (a key), if given."""
        t = self.tables
        edge = t.hierarchy_edge
        child, parent = t.entity.alias("child"), t.entity.alias("parent")
        query = (
            sa.select(
                t.dataset.c.key.label("dataset"),
                t.hierarchy.c.code.label("hierarchy"),
                child.c.key.label("child"),
                parent.c.key.label("parent"),
                edge.c.valid,
            )
            .select_from(edge)
            .join(t.dataset, t.dataset.c.id == edge.c.dataset_id)
            .join(t.hierarchy, t.hierarchy.c.id == edge.c.hierarchy_id)
            .join(child, child.c.id == edge.c.child_id)
            .outerjoin(parent, parent.c.id == edge.c.parent_id)
            .order_by(t.hierarchy.c.code, child.c.key, sa.func.lower(edge.c.valid))
        )
        if about is not None:
            query = query.where(child.c.key == about)
        for row in self.connection.execute(query):
            valid = Period.from_range(row.valid)
            yield row.dataset, Edge(row.hierarchy, row.child, row.parent, valid.start, valid.end)

    def version(self, fact: Edge, ids: Ids) -> sa.ColumnElement[bool]:
        edge = self.table.c
        return sa.and_(
            edge.hierarchy_id == self.hierarchy_ids[fact.hierarchy_code],
            edge.child_id == ids.entities[fact.child],
            self.same_start(fact),
        )

    def columns(self, fact: Edge, ids: Ids) -> dict[str, object]:
        return {
            "hierarchy_id": self.hierarchy_ids[fact.hierarchy_code],
            "child_id": ids.entities[fact.child],
            "parent_id": None if fact.parent is None else ids.entities[fact.parent],
        }
