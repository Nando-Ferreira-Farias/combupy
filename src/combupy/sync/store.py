"""The database side of a sync: locking, loading the registry's state, and writing a plan.

Everything here runs on the sync's connection, inside its one transaction. The store keeps the
dataset and entity rows itself, and each kind of fact's rows through its `FactTable`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert

from combupy.facts import Dataset, DesiredState, Fact
from combupy.periods import Period
from combupy.schema.tables import RegistryTables
from combupy.state import RegistryState, ResolvedEntity
from combupy.sync.aliases import AliasTable
from combupy.sync.attributes import AttributeTable
from combupy.sync.claims import ClaimTable
from combupy.sync.edges import EdgeTable
from combupy.sync.fact_table import FactTable, Ids
from combupy.sync.plan import Close, Delete, Insert, Plan
from combupy.sync.relations import RelationTable

FACT_TABLES: list[type[FactTable[Any]]] = [
    ClaimTable,
    AttributeTable,
    EdgeTable,
    AliasTable,
    RelationTable,
]
"""Where each kind of fact is stored."""


@dataclass(frozen=True)
class StoredEntity:
    """An entity row: its id, and what it resolved to at the last sync."""

    id: int
    resolved: ResolvedEntity


class Store:
    """Reads and writes the registry for one sync."""

    def __init__(self, connection: sa.Connection, tables: RegistryTables) -> None:
        self.connection = connection
        self.tables = tables
        self.fact_tables = {kind.fact: kind(connection, tables) for kind in FACT_TABLES}

    def lock(self) -> None:
        """Wait for other syncs of this registry to finish, until this transaction ends.

        Readers are never blocked. The lock is per registry schema.
        """
        key = sa.func.hashtextextended(f"combupy.sync:{self.tables.schema}", 0)
        self.connection.execute(sa.select(sa.func.pg_advisory_xact_lock(key)))

    def load(self) -> tuple[RegistryState, dict[str, StoredEntity]]:
        """The registry's state, and its entity rows by key."""
        t = self.tables
        datasets = {
            row.key: DesiredState(
                Dataset(row.key, row.kind, row.priority, row.timezone, row.description)
            )
            for row in self.connection.execute(
                sa.select(
                    t.dataset.c.key,
                    t.dataset.c.kind,
                    t.dataset.c.priority,
                    t.dataset.c.timezone,
                    t.dataset.c.description,
                )
            )
        }
        facts: dict[str, list[Fact]] = {key: [] for key in datasets}
        for table in self.fact_tables.values():
            for dataset, fact in table.load():
                facts[dataset].append(fact)
        state = RegistryState(
            {key: desired.with_facts(facts[key]) for key, desired in datasets.items()}
        )
        entities = {
            row.key: StoredEntity(
                row.id,
                ResolvedEntity(row.key, row.code, row.name, Period.from_range(row.lifetime)),
            )
            for row in self.connection.execute(
                sa.select(
                    t.entity.c.id,
                    t.entity.c.key,
                    t.entity.c.name,
                    t.entity.c.lifetime,
                    t.entity_type.c.code,
                ).join_from(t.entity, t.entity_type)
            )
        }
        return state, entities

    def write(
        self,
        plans: Sequence[tuple[Dataset, Plan]],
        before: dict[str, StoredEntity],
        after: dict[str, ResolvedEntity],
    ) -> None:
        """Carry out each dataset's plan, and store the entities as they now resolve.

        Every dataset's deletes run first, then their closes, then their inserts, so that no
        version overlaps another on the way, even across datasets (as an alias's may not).
        """
        t = self.tables
        dataset_ids = [self._save_dataset(dataset) for dataset, _ in plans]
        type_ids = {
            code: id
            for code, id in self.connection.execute(
                sa.select(t.entity_type.c.code, t.entity_type.c.id)
            )
        }
        entity_ids = {key: stored.id for key, stored in before.items()}
        for key in sorted(after.keys() - before.keys()):
            entity = after[key]
            entity_ids[key] = self.connection.execute(
                sa.insert(t.entity)
                .values(
                    type_id=type_ids[entity.type],
                    key=key,
                    name=entity.name,
                    lifetime=entity.lifetime.to_range(),
                )
                .returning(t.entity.c.id)
            ).scalar_one()

        for op in (Delete, Close, Insert):
            for dataset_id, (_, plan) in zip(dataset_ids, plans, strict=True):
                ids = Ids(dataset_id, entity_ids)
                for entry in plan.entries:
                    if not isinstance(entry, op):
                        continue
                    table = self.fact_tables[type(entry.fact)]
                    match entry:
                        case Delete(fact=fact):
                            table.delete(fact, ids)
                        case Close(fact=fact, end=end):
                            table.close(fact, end, ids)
                        case Insert(fact=fact):
                            table.insert(fact, ids)

        for key, entity in after.items():
            if key in before and before[key].resolved != entity:
                self.connection.execute(
                    sa.update(t.entity)
                    .where(t.entity.c.id == entity_ids[key])
                    .values(
                        type_id=type_ids[entity.type],
                        name=entity.name,
                        lifetime=entity.lifetime.to_range(),
                    )
                )
        for key in sorted(before.keys() - after.keys()):
            self.connection.execute(sa.delete(t.entity).where(t.entity.c.id == entity_ids[key]))

    def _save_dataset(self, dataset: Dataset) -> int:
        t = self.tables.dataset
        values = {
            "kind": dataset.kind,
            "priority": dataset.priority,
            "timezone": dataset.timezone,
            "description": dataset.description,
        }
        statement = insert(t).values(key=dataset.key, **values)
        statement = statement.on_conflict_do_update(index_elements=[t.c.key], set_=values)
        return int(self.connection.execute(statement.returning(t.c.id)).scalar_one())
