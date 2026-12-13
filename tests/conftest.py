from __future__ import annotations

import os
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.pool import NullPool
from testcontainers.community.postgres import PostgresContainer

import combupy
from combupy.catalog import load_catalog
from combupy.cli import main
from combupy.conf import Settings, Written
from combupy.registry import Registry, teardown
from combupy.schema import make_migrations, migrate
from tests.support import Project

POSTGRES_IMAGE = "timescale/timescaledb-ha:pg17"
PLAIN_POSTGRES_IMAGE = "postgres:17"


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Project]:
    """Run the test from an empty project directory, isolated from the host's configuration.

    Settings modules, models and command modules that a test writes are imported by combupy, so
    the registry they set up is closed afterwards, and the import path entries and the modules of
    the project directory are removed.
    """
    for name in list(os.environ):
        if name.startswith("COMBUPY_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("NO_COLOR", "1")  # Python 3.14's argparse colours help when forced to.
    monkeypatch.chdir(tmp_path)
    saved_path = list(sys.path)
    project = Project(tmp_path)
    yield project
    teardown()
    sys.path[:] = saved_path
    project.forget_modules()


@pytest.fixture(scope="session")
def postgres() -> Iterator[str]:
    """The URL of a PostgreSQL database with TimescaleDB, in one container for the whole session.

    Needs Docker.

    TimescaleDB's telemetry is off. The image installs TimescaleDB in every new database, and
    every minute TimescaleDB starts a scheduler in each database it finds, which runs the
    telemetry job. That job can be stuck on its call over the network for longer than the 5
    seconds that `DROP DATABASE ... WITH (FORCE)` waits for the sessions it ends, and the drop of
    a test's own database then fails, at random.
    """
    container = PostgresContainer(POSTGRES_IMAGE, driver="psycopg").with_command(
        ["postgres", "-c", "timescaledb.telemetry_level=off"]
    )
    with container:
        yield container.get_connection_url()


@pytest.fixture(scope="session")
def plain_postgres() -> Iterator[str]:
    """The URL of a PostgreSQL database without TimescaleDB, in one container for the whole
    session. Needs Docker."""
    with PostgresContainer(PLAIN_POSTGRES_IMAGE, driver="psycopg") as container:
        yield container.get_connection_url()


@pytest.fixture
def database(project: Project, postgres: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Give the test's project a clean registry schema of its own in the session's database, and
    return the schema's name. The schema is dropped afterwards."""
    schema = f"test_{uuid.uuid4().hex[:12]}"
    monkeypatch.setenv("COMBUPY_DATABASE_URL", postgres)
    monkeypatch.setenv("COMBUPY_REGISTRY_SCHEMA", schema)
    yield schema
    teardown()
    engine = sa.create_engine(postgres, poolclass=NullPool)
    with engine.begin() as connection:
        connection.execute(sa.text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))


@pytest.fixture
def timeseries(database: str, postgres: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Turn time series on for the test's project, with a time-series schema of its own beside
    its registry schema, and return the time-series schema's name. It is dropped afterwards."""
    schema = f"{database}_timeseries"
    monkeypatch.setenv("COMBUPY_TIMESERIES", "true")
    monkeypatch.setenv("COMBUPY_TIMESERIES_SCHEMA", schema)
    yield schema
    teardown()
    engine = sa.create_engine(postgres, poolclass=NullPool)
    with engine.begin() as connection:
        connection.execute(sa.text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))


@pytest.fixture
def fresh_database(
    project: Project, postgres: str, monkeypatch: pytest.MonkeyPatch
) -> Iterator[str]:
    """Give the test's project a database of its own in the session's container, which nothing
    has touched: no registry schema and no extensions beyond PostgreSQL's own. Returns its URL.

    It is made from `template0`, because the image installs TimescaleDB in `template1`, which
    `CREATE DATABASE` copies by default.
    """
    name = f"fresh_{uuid.uuid4().hex[:12]}"
    admin = sa.create_engine(postgres, poolclass=NullPool, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(sa.text(f'CREATE DATABASE "{name}" TEMPLATE template0'))
    url = sa.make_url(postgres).set(database=name).render_as_string(hide_password=False)
    monkeypatch.setenv("COMBUPY_DATABASE_URL", url)
    yield url
    teardown()
    with admin.connect() as connection:
        connection.execute(sa.text(f'DROP DATABASE "{name}" WITH (FORCE)'))


TEST_PROJECT_MODELS = "tests.testproject.models"


@pytest.fixture(scope="session")
def test_project_migrations(postgres: str, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The folder of the test project's migrations, written once for the session."""
    folder = tmp_path_factory.mktemp("testproject") / "migrations"
    written = {
        "DATABASE_URL": postgres,
        "MODELS": [TEST_PROJECT_MODELS],
        "MIGRATIONS_DIR": str(folder),
    }
    settings = Settings(folder.parent, {k: Written(v, "tests") for k, v in written.items()})
    make_migrations(Registry(settings, load_catalog(settings.import_models())))
    return folder


@pytest.fixture
def registry(
    database: str, test_project_migrations: Path, monkeypatch: pytest.MonkeyPatch
) -> Registry:
    """The test project's registry, migrated into the test's own schema and set up."""
    monkeypatch.setenv("COMBUPY_MODELS", TEST_PROJECT_MODELS)
    monkeypatch.setenv("COMBUPY_MIGRATIONS_DIR", str(test_project_migrations))
    registry = combupy.setup()
    migrate(registry)
    return registry


@pytest.fixture
def plain_project(project: Project, database: str, monkeypatch: pytest.MonkeyPatch) -> Project:
    """A project made by `startproject demo`, run from its directory, with a registry schema of
    its own and the catalog the test writes into its models."""
    assert main(["startproject", "demo"]) == 0
    monkeypatch.chdir(project.root / "demo")
    return Project(project.root / "demo")


@pytest.fixture
def demo(project: Project, registry: Registry, monkeypatch: pytest.MonkeyPatch) -> Project:
    """A project made by `startproject demo`, run from its directory, on the test project's
    registry, with plain dates read in America/Santiago."""
    assert main(["startproject", "demo"]) == 0
    monkeypatch.chdir(project.root / "demo")
    monkeypatch.setenv("COMBUPY_TIME_ZONE", "America/Santiago")
    return Project(project.root / "demo")
