"""The configured registry: a project's settings, its checked catalog and its database.

`setup()` makes a registry current, like `django.setup()`. Reads, syncs and migrations use the
current registry, and the first of them sets one up from the project's settings if none is.
"""

from __future__ import annotations

from datetime import UTC, datetime
from functools import cached_property
from typing import TYPE_CHECKING

import sqlalchemy as sa

from combupy.catalog import Catalog, load_catalog
from combupy.conf import Settings, SettingsError, load_settings
from combupy.periods import InstantLike, instant
from combupy.schema.tables import RegistryTables

if TYPE_CHECKING:
    from combupy.timeseries.tables import TimeseriesTables


class Registry:
    """A project's settings and checked catalog, and the database they describe."""

    def __init__(self, settings: Settings, catalog: Catalog) -> None:
        self.settings = settings
        self.catalog = catalog

    @property
    def url(self) -> sa.URL:
        """The database's URL, for SQLAlchemy with psycopg (3).

        DATABASE_URL may name any PostgreSQL driver, or none (`postgresql://...`): combupy always
        connects with psycopg.
        """
        url = sa.make_url(self.settings.DATABASE_URL)
        if url.get_backend_name() not in ("postgresql", "postgres"):
            raise SettingsError(
                f"DATABASE_URL must be a PostgreSQL URL, not {url.drivername}://..."
            )
        return url.set(drivername="postgresql+psycopg")

    @cached_property
    def engine(self) -> sa.Engine:
        """The engine that reads and syncs use, with a pool of connections as the DATABASE_POOL_*
        settings size it."""
        return sa.create_engine(
            self.url,
            pool_size=self.settings.DATABASE_POOL_SIZE,
            max_overflow=self.settings.DATABASE_POOL_MAX_OVERFLOW,
            pool_timeout=self.settings.DATABASE_POOL_TIMEOUT,
        )

    @cached_property
    def tables(self) -> RegistryTables:
        """The registry's tables, in the registry schema."""
        return RegistryTables(self.catalog, self.settings.REGISTRY_SCHEMA)

    @cached_property
    def timeseries_tables(self) -> TimeseriesTables:
        """The tables of tickers and series, in TIMESERIES_SCHEMA."""
        from combupy.timeseries.tables import TimeseriesTables  # It imports this module.

        return TimeseriesTables(self.settings.TIMESERIES_SCHEMA, self.tables)

    def instant(self, value: InstantLike | None) -> datetime:
        """The instant `value` means, in TIME_ZONE (None: now)."""
        if value is None:
            return datetime.now(UTC)
        return instant(value, self.settings.TIME_ZONE)

    def close(self) -> None:
        """Release the registry's database connections."""
        if "engine" in self.__dict__:
            self.engine.dispose()


_current: Registry | None = None


def setup(settings: Settings | None = None) -> Registry:
    """Load the models of `settings` (default: the current project's), check the catalog, and make
    the registry current.

    Raises `combupy.conf.SettingsError` for broken settings, or for time series turned on without
    `combupy[timeseries]`, and `combupy.catalog.CatalogError` for catalog mistakes.
    """
    global _current
    if settings is None:
        settings = load_settings()
    if settings.TIMESERIES:
        _check_timeseries_installed()
    registry = Registry(settings, load_catalog(settings.import_models()))
    teardown()
    _current = registry
    return registry


def _check_timeseries_installed() -> None:
    """Raise SettingsError unless `combupy[timeseries]`'s dependencies are installed."""
    try:
        import pydantic  # noqa: F401
    except ImportError:
        raise SettingsError(
            "time series are on (TIMESERIES), but Pydantic, which they need, is missing:"
            " install combupy[timeseries]"
        ) from None


def current() -> Registry:
    """The current registry, set up from the project's settings if there is none yet."""
    return _current if _current is not None else setup()


def teardown() -> None:
    """Close the current registry, if any. The next read or sync sets one up again."""
    global _current
    if _current is not None:
        _current.close()
        _current = None
