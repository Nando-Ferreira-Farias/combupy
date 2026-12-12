"""The configured registry: a project's settings, its checked catalog and its database.

`setup()` makes a registry current, like `django.setup()`. Reads, syncs and migrations use the
current registry, and the first of them sets one up from the project's settings if none is.
"""

from __future__ import annotations

import sqlalchemy as sa

from combupy.catalog import Catalog, load_catalog
from combupy.conf import Settings, SettingsError, load_settings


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
            raise SettingsError(f"DATABASE_URL must be a PostgreSQL URL, not {url.drivername}://...")
        return url.set(drivername="postgresql+psycopg")

    def close(self) -> None:
        """Release the registry's database connections."""


_current: Registry | None = None


def setup(settings: Settings | None = None) -> Registry:
    """Load the models of `settings` (default: the current project's), check the catalog, and make
    the registry current.

    Raises `combupy.conf.SettingsError` for broken settings and `combupy.catalog.CatalogError` for
    catalog mistakes.
    """
    global _current
    if settings is None:
        settings = load_settings()
    registry = Registry(settings, load_catalog(settings.import_models()))
    teardown()
    _current = registry
    return registry


def current() -> Registry:
    """The current registry, set up from the project's settings if there is none yet."""
    return _current if _current is not None else setup()


def teardown() -> None:
    """Close the current registry, if any. The next read or sync sets one up again."""
    global _current
    if _current is not None:
        _current.close()
        _current = None
