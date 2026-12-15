from __future__ import annotations

import os
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path

import httpx2
import pytest
import sqlalchemy as sa
from sqlalchemy.pool import NullPool
from starlette.testclient import TestClient
from testcontainers.community.postgres import PostgresContainer

import combupy
from combupy.catalog import load_catalog
from combupy.cli import main
from combupy.conf import Settings, Written
from combupy.data_contract import read_folder
from combupy.registry import Registry, teardown
from combupy.schema import make_migrations, migrate
from combupy.sync import Alias, Dataset, DesiredState, RelationVersion, sync
from combupy.web import get_asgi_application, get_wsgi_application
from tests.support import Project
from tests.testproject.models import Supply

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


TEST_PROJECT_DATA = Path(__file__).parent / "testproject" / "data"
"""The test project's dataset folders."""


@pytest.fixture
def project_data(registry: Registry) -> Registry:
    """The test project's registry, with its three datasets synced: cl.curated, test.sample and
    test.other."""
    for dataset in ("cl.curated", "test.sample", "test.other"):
        sync(read_folder(TEST_PROJECT_DATA / dataset).desired_state())
    return registry


GRID = DesiredState(
    Dataset(
        "test.grid",
        kind="source",
        priority=50,
        timezone="America/Santiago",
        description="The grid operator's codes for facilities, and the supplies it records.",
    ),
    aliases=[
        Alias("cl.machine.m1", "cl.cen", "101", "2015-03-01", "2020-07-01"),
        Alias("cl.site.s", "cl.cen", "101", "2020-07-01"),
        Alias("cl.site.t", "cl.cen", "T/1", "2018-01-01"),
    ],
    relations=[
        RelationVersion(
            Supply,
            {"machine": "cl.machine.m1", "site": "cl.site.s"},
            {"share": "0.8"},
            "2018-01-01",
        ),
        RelationVersion(
            Supply,
            {"machine": "cl.machine.m2", "site": "cl.site.t"},
            {"share": 1},
            "2018-01-01",
            "2024-07-01",
        ),
    ],
)
"""A fourth dataset, beside the test project's folders: the grid operator's (priority 50). Its
code 101 (scheme `cl.cen`) names machine m1 until site S takes it over on 2020-07-01, and it
records its own supplies: m1 gives site S 0.8 of its output, where test.sample says all of it,
and m2 supplies site T until it ends."""


@pytest.fixture
def grid_data(project_data: Registry) -> Registry:
    """The test project's registry, with its three datasets and test.grid (`GRID`) synced."""
    sync(GRID)
    return project_data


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


@pytest.fixture
def client(demo: Project) -> Iterator[TestClient]:
    """An HTTP client of the `demo` project's ASGI application, which serves the test project's
    registry.

    The application is built when the test asks for the client: a fixture that changes settings
    the application reads when it is built (such as TIMESERIES) must come before it. The client
    doesn't run the application's lifespan, as a2wsgi doesn't.
    """
    client = TestClient(get_asgi_application())
    yield client
    client.close()


TEST_PROJECT_URLS = "tests.testproject.urls"


@pytest.fixture
def project_routes(demo: Project, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """An HTTP client of the `demo` project's ASGI application, serving the test project's routes
    (`tests/testproject/urls.py`): the project's own, beside combupy's built-in routes under
    `/api/`.

    The routes' module is imported afresh for the test, as `demo`'s own `urls.py` is.
    """
    monkeypatch.setenv("COMBUPY_ROOT_URLCONF", TEST_PROJECT_URLS)
    monkeypatch.delitem(sys.modules, TEST_PROJECT_URLS, raising=False)
    client = TestClient(get_asgi_application())
    yield client
    client.close()
    sys.modules.pop(TEST_PROJECT_URLS, None)


@pytest.fixture
def wsgi_client(demo: Project) -> Iterator[httpx2.Client]:
    """An HTTP client of the `demo` project's WSGI application, as `client` is of its ASGI
    application."""
    transport = httpx2.WSGITransport(app=get_wsgi_application())
    with httpx2.Client(transport=transport, base_url="http://testserver") as client:
        yield client
