"""How relation versions are stored: in the relation's table, one row per version.

A row holds the ids of the entities in its entity columns, and the ids of codes and entities in its
other columns, where a version holds their keys and codes. A dataset has at most one version of a
relation between the same entities starting at a given instant, so the entities and the start
pick it out.
"""

from __future__ import annotations

from collections.abc import Iterator

import sqlalchemy as sa

from combupy.facts import RelationVersion
from combupy.models import Code, Reference
from combupy.periods import Period
from combupy.sync.fact_table import FactTable, Ids


class RelationTable(FactTable[RelationVersion]):
    fact = RelationVersion

    def table_of(self, fact: RelationVersion) -> sa.Table:
        return self.tables.relations[fact.relation_code]

    def load(self) -> Iterator[tuple[str, RelationVersion]]:
        t = self.tables
        for code, table in t.relations.items():
            info = t.catalog.relations[code]
            entities = [t.relation_value(code, name) for name in info.entities]
            query = (
                sa.select(t.dataset.c.key, table.c.valid, *entities)
                .add_columns(*[t.relation_value(code, name) for name in info.columns])
                .join_from(table, t.dataset)
                .order_by(*[key.collate("C") for key in entities])
                .order_by(sa.func.lower(table.c.valid).nulls_first())
            )
            for dataset, valid, *values in self.connection.execute(query):
                period = Period.from_range(valid)
                keys = dict(zip(info.entities, values[: len(info.entities)], strict=True))
                columns = dict(zip(info.columns, values[len(info.entities) :], strict=True))
                yield dataset, RelationVersion(code, keys, columns, period.start, period.end)

    def version(self, fact: RelationVersion, ids: Ids) -> sa.ColumnElement[bool]:
        table = self.table_of(fact)
        entities = self.tables.catalog.relations[fact.relation_code].entities
        start = fact.period.start
        return sa.and_(
            *[
                table.c[entities[name].column] == ids.entities[key]
                for name, key in fact.entities.items()
            ],
            sa.func.lower_inf(table.c.valid)
            if start is None
            else sa.func.lower(table.c.valid) == start,
        )

    def columns(self, fact: RelationVersion, ids: Ids) -> dict[str, object]:
        info = self.tables.catalog.relations[fact.relation_code]
        row: dict[str, object] = {
            info.entities[name].column: ids.entities[key] for name, key in fact.entities.items()
        }
        for name, value in fact.columns.items():
            column = info.columns[name]
            if isinstance(column, Code):
                value = self.tables.code_id(column.table_code, str(value))
            elif isinstance(column, Reference):
                value = ids.entities[str(value)]
            row[column.column] = value
        return row
