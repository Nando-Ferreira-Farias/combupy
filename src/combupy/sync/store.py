"""The database side of a sync: locking, loading the registry's state, and writing a plan.

Everything here runs on the sync's connection, inside its one transaction.
"""

from __future__ import annotations

from dataclasses import dataclass

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert

from combupy.facts import Claim, Dataset, DesiredState
from combupy.periods import Period
from combupy.schema.tables import RegistryTables
from combupy.state import RegistryState, ResolvedEntity
from combupy.sync.plan import Close, Delete, Insert, Plan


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
        claims: dict[str, list[Claim]] = {key: [] for key in datasets}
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
            claims[row.dataset].append(
                Claim(row.key, row.code, row.name, lifetime.start, lifetime.end)
            )
        state = RegistryState(
            {
                key: DesiredState(desired.dataset, tuple(claims[key]))
                for key, desired in datasets.items()
            }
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
        desired: DesiredState,
        plan: Plan,
        before: dict[str, StoredEntity],
        after: dict[str, ResolvedEntity],
    ) -> None:
        """Carry out `plan`, and store the entities as they now resolve."""
        t = self.tables
        dataset_id = self._save_dataset(desired.dataset)
        type_ids = {
            code: id
            for code, id in self.connection.execute(
                sa.select(t.entity_type.c.code, t.entity_type.c.id)
            )
        }
        ids = {key: stored.id for key, stored in before.items()}
        for key in plan.created:
            entity = after[key]
            ids[key] = self.connection.execute(
                sa.insert(t.entity)
                .values(
                    type_id=type_ids[entity.type],
                    key=key,
                    name=entity.name,
                    lifetime=entity.lifetime.to_range(),
                )
                .returning(t.entity.c.id)
            ).scalar_one()

        claim = t.entity_claim.c
        for entry in plan.entries:
            assert isinstance(entry.fact, Claim)
            this = sa.and_(claim.entity_id == ids[entry.fact.key], claim.dataset_id == dataset_id)
            match entry:
                case Delete():
                    self.connection.execute(sa.delete(t.entity_claim).where(this))
                case Close(fact=fact, end=end):
                    lifetime = Period(fact.lifetime.start, end)
                    self.connection.execute(
                        sa.update(t.entity_claim).where(this).values(lifetime=lifetime.to_range())
                    )
                case Insert(fact=fact):
                    self.connection.execute(
                        sa.insert(t.entity_claim).values(
                            entity_id=ids[fact.key],
                            dataset_id=dataset_id,
                            name=fact.name,
                            lifetime=fact.lifetime.to_range(),
                        )
                    )

        for key, entity in after.items():
            if key in before and before[key].resolved != entity:
                self.connection.execute(
                    sa.update(t.entity)
                    .where(t.entity.c.id == ids[key])
                    .values(
                        type_id=type_ids[entity.type],
                        name=entity.name,
                        lifetime=entity.lifetime.to_range(),
                    )
                )
        for key in plan.removed:
            self.connection.execute(sa.delete(t.entity).where(t.entity.c.id == ids[key]))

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
