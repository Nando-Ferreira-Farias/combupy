"""How claims are stored: one row per entity and dataset, with the entity type and the lifetime
the dataset's claim gives it.

The entity's row holds the type its claims resolve to, the most specific of theirs.
"""

from __future__ import annotations

from collections.abc import Iterator
from functools import cached_property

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

    @cached_property
    def type_ids(self) -> dict[str, int]:
        """Every entity type's id by code."""
        entity_type = self.tables.entity_type
        rows = self.connection.execute(sa.select(entity_type.c.code, entity_type.c.id))
        return {code: id for code, id in rows}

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
            .select_from(t.entity_claim)
            .join(t.dataset, t.dataset.c.id == t.entity_claim.c.dataset_id)
            .join(t.entity, t.entity.c.id == t.entity_claim.c.entity_id)
            .join(t.entity_type, t.entity_type.c.id == t.entity_claim.c.type_id)
            .order_by(t.entity.c.key)
        )
        for row in self.connection.execute(query):
            lifetime = Period.from_range(row.lifetime)
            yield row.dataset, Claim(row.key, row.code, row.name, lifetime.start, lifetime.end)

    def version(self, fact: Claim, ids: Ids) -> sa.ColumnElement[bool]:
        return self.table.c.entity_id == ids.entities[fact.key]

    def columns(self, fact: Claim, ids: Ids) -> dict[str, object]:
        return {
            "entity_id": ids.entities[fact.key],
            "type_id": self.type_ids[fact.type_code],
            "name": fact.name,
        }
