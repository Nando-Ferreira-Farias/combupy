"""Data tables: the hypertables in TIMESERIES_SCHEMA that tickers store their points in.

The first ticker that names a data table creates it (ADR-0004), as `combupy.timeseries.tables`
shapes it, and makes it a hypertable on `ref_ts`, in chunks of TIMESERIES_CHUNK_INTERVAL, with no
compression or retention policy. Later tickers that name it must store the same kind of point: the
same value type, on the same time axis. A data table stays when its last ticker goes, so what it
holds is read from the table itself, not from the tickers that name it.

Everything here runs on the connection of a change to the tickers, inside its
transaction. Creating a data table takes a lock that serializes the creation of data tables in the
schema until the transaction ends. Take it after every ticker lock the transaction needs.
"""

from __future__ import annotations

from datetime import timedelta

import sqlalchemy as sa

from combupy.timeseries.definitions import PointKind, Storage
from combupy.timeseries.tables import VALUE_COLUMN_TYPES, data_table


class DataTables:
    """The data tables of one time-series schema, on a connection."""

    def __init__(self, connection: sa.Connection, schema: str, chunk_interval: timedelta) -> None:
        self.connection = connection
        self.schema = schema
        self.chunk_interval = chunk_interval

    def point_kind(self, name: str) -> PointKind | None:
        """The kind of point the data table `name` holds, or None if there is no table `name`.

        Raises `ValueError` if there is a table `name` that isn't a data table.
        """
        rows = self.connection.execute(
            sa.text(
                "SELECT column_name, data_type FROM information_schema.columns"
                " WHERE table_schema = :schema AND table_name = :name"
            ),
            {"schema": self.schema, "name": name},
        ).all()
        if not rows:
            return None
        columns = {row.column_name: row.data_type for row in rows}
        value_types = {
            column_type().compile(dialect=self.connection.dialect).lower(): value_type
            for value_type, column_type in VALUE_COLUMN_TYPES.items()
        }  # By the type of the `value` column, as `information_schema.columns` names it.
        value_type = value_types.get(columns.get("value", ""))
        if value_type is None or not {"series_id", "ref_ts"} <= columns.keys():
            raise ValueError(f"the time-series schema has a table {name} that isn't a data table")
        return PointKind(value_type, "double" if "issue_ts" in columns else "single")

    def provide(self, storage: Storage) -> list[str]:
        """Create the data table that `storage` names, for its kind of point, unless it exists.
        Returns why points of that kind can't go in it, if they can't."""
        try:
            kind = self.point_kind(storage.data_table)
            if kind is None:
                self._lock()
                kind = self.point_kind(storage.data_table)
        except ValueError as error:
            return [str(error)]
        if kind is not None:
            return kind.mismatches(storage)
        self._create(storage)
        return []

    def _create(self, storage: Storage) -> None:
        table = data_table(self.schema, storage)
        table.create(self.connection)
        self.connection.execute(
            sa.text(
                "SELECT create_hypertable(CAST(:table AS regclass), by_range('ref_ts', :interval))"
            ),
            {
                "table": self.connection.dialect.identifier_preparer.format_table(table),
                "interval": self.chunk_interval,
            },
        )

    def _lock(self) -> None:
        """Wait for other transactions that create data tables in the schema to end, and keep
        others from creating one until this transaction ends."""
        key = sa.func.hashtext(f"combupy.data_tables:{self.schema}")
        self.connection.execute(sa.select(sa.func.pg_advisory_xact_lock(key, 0)))
