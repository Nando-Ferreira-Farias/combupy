"""The datasets in the registry::

    datasets()      # every dataset, in the order they win

A dataset is in the registry once it has been synced.
"""

from __future__ import annotations

import sqlalchemy as sa

from combupy.facts import Dataset
from combupy.registry import current


def datasets() -> list[Dataset]:
    """Every dataset in the registry, in the order they win when they disagree: by priority (the
    lowest number first), then by key (as Python sorts keys)."""
    registry = current()
    t = registry.tables
    query = sa.select(*t.dataset_columns()).order_by(*t.dataset_rank())
    with registry.engine.connect() as connection:
        return [Dataset(*row) for row in connection.execute(query)]
