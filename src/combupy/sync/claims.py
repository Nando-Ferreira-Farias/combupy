"""How claims are stored: one row per entity and dataset, its lifetime the claimed one.

A claim row holds no entity type: the entity's row does, and every claim of it states that type.
"""

from __future__ import annotations

from collections.abc import Iterator

import sqlalchemy as sa

from combupy.facts import Claim
from combupy.periods import Period
from combupy.sync.fact_table import FactTable, Ids


class ClaimTable(FactTable[Claim]):
    fact = Claim
    period_column = "lifetime"

    @property
    def table(self) -> sa.Table:
        return self.tables.entity_claim

    def load(self) -> Iterator[tuple[str, Claim]]:
        t = self.tables
        query = (
            sa.select(
                t.dataset.c.key.label("dataset"),
                t.entity.c.key,
                t.entity_type.c.code,
                t.entity_claim.c.name,
                t.entity_claim.c.lifetime,
            )
            .join_from(t.entity_claim, t.dataset)
            .join(t.entity)
            .join(t.entity_type)
            .order_by(t.entity.c.key)
        )
        for row in self.connection.execute(query):
            lifetime = Period.from_range(row.lifetime)
            yield row.dataset, Claim(row.key, row.code, row.name, lifetime.start, lifetime.end)

    def version(self, fact: Claim, ids: Ids) -> sa.ColumnElement[bool]:
        return self.table.c.entity_id == ids.entities[fact.key]

    def columns(self, fact: Claim, ids: Ids) -> dict[str, object]:
        return {"entity_id": ids.entities[fact.key], "name": fact.name}
