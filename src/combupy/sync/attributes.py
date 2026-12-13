"""How attribute versions are stored: in the attribute table of the entity type that declares them.

Each row is one dataset's version of one entity's attributes of that type. A dataset has at most
one version of an entity's attributes starting at a given instant, so the start picks it out.

A version holds codes and entity keys where the row holds the ids of the codes' rows and of the
entities.
"""

from __future__ import annotations

from collections.abc import Iterator

import sqlalchemy as sa

from combupy.facts import AttributeVersion
from combupy.models import Code, Reference
from combupy.periods import Period
from combupy.sync.fact_table import FactTable, Ids


class AttributeTable(FactTable[AttributeVersion]):
    fact = AttributeVersion

    def table_of(self, fact: AttributeVersion) -> sa.Table:
        return self.tables.attributes[fact.type_code]

    def load(self) -> Iterator[tuple[str, AttributeVersion]]:
        t = self.tables
        for code, table in t.attributes.items():
            names = list(t.catalog.entity_types[code].attributes)
            query = (
                sa.select(t.dataset.c.key, t.entity.c.key, table.c.valid)
                .add_columns(*[t.attribute_value(code, name) for name in names])
                .join_from(table, t.dataset)
                .join(t.entity, t.entity.c.id == table.c.entity_id)
                .order_by(t.entity.c.key, sa.func.lower(table.c.valid).nulls_first())
            )
            for dataset, key, valid, *values in self.connection.execute(query):
                period = Period.from_range(valid)
                attributes = dict(zip(names, values, strict=True))
                yield dataset, AttributeVersion(key, code, attributes, period.start, period.end)

    def version(self, fact: AttributeVersion, ids: Ids) -> sa.ColumnElement[bool]:
        table = self.table_of(fact)
        start = fact.period.start
        return sa.and_(
            table.c.entity_id == ids.entities[fact.key],
            sa.func.lower_inf(table.c.valid)
            if start is None
            else sa.func.lower(table.c.valid) == start,
        )

    def columns(self, fact: AttributeVersion, ids: Ids) -> dict[str, object]:
        declared = self.tables.catalog.entity_types[fact.type_code].attributes
        row: dict[str, object] = {"entity_id": ids.entities[fact.key]}
        for name, value in fact.attributes.items():
            attribute = declared[name]
            if isinstance(attribute, Code):
                value = self.tables.code_id(attribute.table_code, str(value))
            elif isinstance(attribute, Reference):
                value = ids.entities[str(value)]
            row[attribute.column] = value
        return row
