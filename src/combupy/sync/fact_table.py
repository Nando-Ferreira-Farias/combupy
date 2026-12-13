"""How a kind of fact is stored: the table of every dataset's versions of it.

A sync loads every version of every kind of fact, then carries out its plan's entries, each on
its fact's table: it deletes, closes and inserts versions of its own dataset only.

To store a new kind of fact, subclass `FactTable`, then add the subclass to
`combupy.sync.store.FACT_TABLES`. It names the fact class it stores, its table and the column of
the validity period, and it writes `load`, `version` and `columns`. Deleting, closing and inserting
follow from those. A kind stored in several tables (attribute versions, one table per entity type)
writes `table_of` instead of `table`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import ClassVar

import sqlalchemy as sa

from combupy.facts import Fact
from combupy.periods import Period
from combupy.schema.tables import RegistryTables


@dataclass(frozen=True)
class Ids:
    """The ids that a sync's writes refer to."""

    dataset: int
    """The id of the sync's dataset."""
    entities: Mapping[str, int]
    """Every entity's id by key, the entities the sync creates included."""


class FactTable[F: Fact](ABC):
    """The table that holds every dataset's versions of one kind of fact."""

    fact: ClassVar[type]
    """The class of the facts it stores."""
    period_column: ClassVar[str] = "valid"
    """The column of the validity period."""

    def __init__(self, connection: sa.Connection, tables: RegistryTables) -> None:
        self.connection = connection
        self.tables = tables

    @property
    def table(self) -> sa.Table:
        """The table, which has a `dataset_id` column."""
        raise NotImplementedError

    def table_of(self, fact: F) -> sa.Table:
        """The table that holds `fact`'s versions: `table`, for a kind stored in one table."""
        return self.table

    @abstractmethod
    def load(self) -> Iterable[tuple[str, F]]:
        """Every dataset's versions, normalized, each with its dataset's key."""

    @abstractmethod
    def version(self, fact: F, ids: Ids) -> sa.ColumnElement[bool]:
        """What picks out the version `fact` among the rows of the sync's dataset: usually its
        identity's columns and `same_start`, as a dataset has one version of a fact from each
        instant."""

    @abstractmethod
    def columns(self, fact: F, ids: Ids) -> dict[str, object]:
        """The row of the version `fact`, but for its dataset and validity period."""

    def same_start(self, fact: F) -> sa.ColumnElement[bool]:
        """What picks out the rows whose validity period starts where `fact`'s does."""
        period = self.table_of(fact).c[self.period_column]
        start = fact.period.start
        return sa.func.lower_inf(period) if start is None else sa.func.lower(period) == start

    def delete(self, fact: F, ids: Ids) -> None:
        self.connection.execute(sa.delete(self.table_of(fact)).where(self._row(fact, ids)))

    def close(self, fact: F, end: datetime | None, ids: Ids) -> None:
        period = Period(fact.period.start, end)
        self.connection.execute(
            sa.update(self.table_of(fact))
            .where(self._row(fact, ids))
            .values({self.period_column: period.to_range()})
        )

    def insert(self, fact: F, ids: Ids) -> None:
        self.connection.execute(
            sa.insert(self.table_of(fact)).values(
                {
                    **self.columns(fact, ids),
                    "dataset_id": ids.dataset,
                    self.period_column: fact.period.to_range(),
                }
            )
        )

    def _row(self, fact: F, ids: Ids) -> sa.ColumnElement[bool]:
        return sa.and_(self.table_of(fact).c.dataset_id == ids.dataset, self.version(fact, ids))
