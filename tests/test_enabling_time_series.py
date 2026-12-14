"""Turning time series on: `migrate` creates TimescaleDB and the ticker and series
tables."""

from __future__ import annotations

import sys
from collections.abc import Callable

import pytest
import sqlalchemy as sa
from sqlalchemy.pool import NullPool

from combupy.cli import main
from combupy.conf import SettingsError
from combupy.timeseries import (
    EntityDimension,
    Query,
    Ticker,
    ValueDimension,
    create_ticker,
    read_points,
    tickers,
    write_points,
)
from tests.support import Project, run

CORE = "Applied combupy_0001: the registry's core tables\n"
TIMESERIES = "Applied timeseries_0001: the ticker and series tables\n"
TICKER_TABLES = {"ticker", "ticker_dimension", "series"}


def query(url: str, sql: str) -> set[str]:
    """The values of the first column of what `sql` returns."""
    engine = sa.create_engine(url, poolclass=NullPool)
    try:
        with engine.connect() as connection:
            return set(connection.execute(sa.text(sql)).scalars())
    finally:
        engine.dispose()


def extensions(url: str) -> set[str]:
    return query(url, "SELECT extname FROM pg_extension")


def schemas(url: str) -> set[str]:
    return query(url, "SELECT nspname FROM pg_namespace")


def tables(url: str, schema: str) -> set[str]:
    return query(url, f"SELECT tablename FROM pg_tables WHERE schemaname = '{schema}'")


@pytest.fixture
def fresh_demo(project: Project, fresh_database: str, monkeypatch: pytest.MonkeyPatch) -> str:
    """A project made by `startproject demo`, run from its directory, on a fresh database: the
    server has TimescaleDB, but the database doesn't have the extension yet. Returns the
    database's URL."""
    assert "timescaledb" not in extensions(fresh_database)
    assert main(["startproject", "demo"]) == 0
    monkeypatch.chdir(project.root / "demo")
    return fresh_database


def test_migrate_with_time_series_on_creates_timescaledb_and_the_time_series_catalog(
    fresh_demo: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("COMBUPY_TIMESERIES", "true")
    monkeypatch.setenv("COMBUPY_TIMESERIES_SCHEMA", "series_data")

    first = run(["migrate"], capsys)
    second = run(["migrate"], capsys)

    assert first == (0, CORE + TIMESERIES, "")
    assert second == (0, "No migrations to apply.\n", "")
    assert "timescaledb" in extensions(fresh_demo)
    assert TICKER_TABLES <= tables(fresh_demo, "series_data")


def test_migrate_with_time_series_off_creates_no_time_series_schema_and_no_timescaledb(
    fresh_demo: str, capsys: pytest.CaptureFixture[str]
) -> None:
    result = run(["migrate"], capsys)

    assert result == (0, CORE, "")
    assert "timescaledb" not in extensions(fresh_demo)
    assert "timeseries" not in schemas(fresh_demo)


def test_turning_time_series_off_again_leaves_migrate_as_in_0_1(
    fresh_demo: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("COMBUPY_TIMESERIES", "true")
    assert main(["migrate"]) == 0
    monkeypatch.delenv("COMBUPY_TIMESERIES")

    result = run(["migrate"], capsys)
    check = run(["makemigrations", "--check"], capsys)

    assert result == (0, "No migrations to apply.\n", "")
    assert check == (0, "No changes detected.\n", "")
    assert TICKER_TABLES <= tables(fresh_demo, "timeseries")


def test_migrate_with_time_series_on_stops_on_a_database_without_timescaledb_changing_nothing(
    project: Project,
    plain_postgres: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["startproject", "demo"]) == 0
    monkeypatch.chdir(project.root / "demo")
    monkeypatch.setenv("COMBUPY_DATABASE_URL", plain_postgres)
    monkeypatch.setenv("COMBUPY_TIMESERIES", "true")
    before = (schemas(plain_postgres), extensions(plain_postgres))

    exit_code, out, err = run(["migrate"], capsys)

    assert (exit_code, out) == (1, "")
    assert err == (
        "combupy: error: time series are on (TIMESERIES), but the database can't have"
        ' TimescaleDB: extension "timescaledb" is not available. Install TimescaleDB on the'
        " database's server, or turn TIMESERIES off.\n"
    )
    assert (schemas(plain_postgres), extensions(plain_postgres)) == before


def test_combupy_stops_when_time_series_are_on_without_pydantic(
    project: Project, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["startproject", "demo"]) == 0
    monkeypatch.chdir(project.root / "demo")
    monkeypatch.setenv("COMBUPY_TIMESERIES", "true")
    monkeypatch.setitem(sys.modules, "pydantic", None)  # As if it weren't installed.

    result = run(["migrate"], capsys)

    assert result == (
        2,
        "",
        "combupy: error: time series are on (TIMESERIES), but Pydantic, which they need, is"
        " missing: install combupy[timeseries]\n",
    )


REGIONS = """
    from combupy import models


    class Region(models.EntityType):
        class Meta:
            code = "region"
            name = "Region"
"""


@pytest.mark.usefixtures("timeseries")
def test_makemigrations_check_stays_clean_with_time_series_on(
    plain_project: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    plain_project.write("demo/models/__init__.py", REGIONS)
    assert main(["makemigrations"]) == 0
    assert main(["migrate"]) == 0

    result = run(["makemigrations", "--check"], capsys)

    assert result == (0, "No changes detected.\n", "")


@pytest.mark.usefixtures("timeseries")
def test_makemigrations_check_stays_clean_once_tickers_have_created_data_tables(
    plain_project: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    plain_project.write("demo/models/__init__.py", REGIONS)
    assert main(["makemigrations"]) == 0
    assert main(["migrate"]) == 0
    dimensions = (EntityDimension("region", "region"), ValueDimension("scenario"))
    create_ticker(Ticker("FDEMAND", "Demand", "float", "single", "demand", dimensions))
    create_ticker(Ticker("FDEMANDFC", "Demand forecast", "float", "double", "forecasts"))

    result = run(["makemigrations", "--check"], capsys)

    assert result == (0, "No changes detected.\n", "")


@pytest.mark.usefixtures("registry")
@pytest.mark.parametrize(
    "call",
    [
        tickers,
        lambda: write_points("FDEMAND", [{"ref_ts": "2026-01-01", "value": 1.0}]),
        lambda: read_points(Query(ticker="FDEMAND")),
    ],
    ids=["tickers", "write_points", "read_points"],
)
def test_tickers_and_their_points_need_time_series_on(call: Callable[[], object]) -> None:
    with pytest.raises(
        SettingsError, match="time series are off: turn TIMESERIES on, then run migrate"
    ):
        call()
