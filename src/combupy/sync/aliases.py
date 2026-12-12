"""How aliases are stored: one row per version of a (scheme, code), with its entity and dataset.

The table's exclusion constraint keeps the versions of a (scheme, code) from overlapping across
all datasets, so a code means one entity at a time. The rules refuse an overlap before the write.
"""

from __future__ import annotations

from collections.abc import Iterator

import sqlalchemy as sa

from combupy.facts import Alias
from combupy.periods import Period
from combupy.sync.fact_table import FactTable, Ids


class AliasTable(FactTable[Alias]):
    fact = Alias

    @property
    def table(self) -> sa.Table:
        return self.tables.entity_alias

    def load(self) -> Iterator[tuple[str, Alias]]:
        t = self.tables
        query = (
            sa.select(
                t.dataset.c.key.label("dataset"),
                t.entity.c.key,
                t.entity_alias.c.scheme,
                t.entity_alias.c.code,
                t.entity_alias.c.valid,
            )
            .join_from(t.entity_alias, t.dataset)
            .join(t.entity)
            .order_by(t.entity_alias.c.scheme, t.entity_alias.c.code, t.entity_alias.c.valid)
        )
        for row in self.connection.execute(query):
            valid = Period.from_range(row.valid)
            yield row.dataset, Alias(row.key, row.scheme, row.code, valid.start, valid.end)

    def version(self, fact: Alias, ids: Ids) -> sa.ColumnElement[bool]:
        valid = self.table.c.valid
        start = fact.period.start
        return sa.and_(
            self.table.c.scheme == fact.scheme,
            self.table.c.code == fact.code,
            sa.func.lower_inf(valid) if start is None else sa.func.lower(valid) == start,
        )

    def columns(self, fact: Alias, ids: Ids) -> dict[str, object]:
        return {"scheme": fact.scheme, "code": fact.code, "entity_id": ids.entities[fact.key]}
