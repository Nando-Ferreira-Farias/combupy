"""Tickers: a data engineer creates them at runtime through the Python API, reads their
definitions back, and edits their labels.

The story is power generation by plant (sites of the test project), fuel and scenario, stored in a
`generation` data table, with hourly market prices beside it.
"""

from __future__ import annotations

import dataclasses
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import pytest
import sqlalchemy as sa

import combupy
from combupy.registry import Registry
from combupy.timeseries import (
    TIME_AXIS_MODES,
    VALUE_TYPES,
    EntityDimension,
    Ticker,
    TickerError,
    TimeAxisMode,
    ValueDimension,
    ValueType,
    create_ticker,
    get_ticker,
    tickers,
    update_ticker,
)
from combupy.timeseries.store import TickerStore
from tests.testproject.models import Site

pytestmark = pytest.mark.usefixtures("timeseries", "registry")

GENERATION = Ticker(
    "FPOWERGEN",
    "Power generation",
    value_type="float",
    time_axis_mode="single",
    data_table="generation",
    dimensions=[
        EntityDimension("power_plant", Site),
        ValueDimension("fuel"),
        ValueDimension("scenario"),
    ],
    description="Hourly generation by plant, fuel and scenario",
    unit="MWh",
)
"""A ticker as a data engineer writes it, with the entity type of its dimension as a class."""


@dataclass(frozen=True)
class StoredDataTable:
    """A data table as the database holds it."""

    columns: dict[str, str]
    """Each column's type, as `information_schema.columns` names it."""
    primary_key: list[str]
    chunk_interval: timedelta
    jobs: int
    """How many background jobs (compression, retention...) TimescaleDB runs on it."""


def stored_data_table(registry: Registry, name: str) -> StoredDataTable | None:
    """The data table `name` in the time-series schema, as the database holds it (a hypertable),
    or None if there is none."""
    schema = registry.settings.TIMESERIES_SCHEMA
    where = {"schema": schema, "name": name}
    with registry.engine.connect() as connection:

        def scalars(sql: str) -> list[Any]:
            return list(connection.execute(sa.text(sql), where).scalars())

        intervals = scalars(
            "SELECT time_interval FROM timescaledb_information.dimensions"
            " WHERE hypertable_schema = :schema AND hypertable_name = :name"
            " AND column_name = 'ref_ts'"
        )
        if not intervals:
            return None
        columns = connection.execute(
            sa.text(
                "SELECT column_name, data_type FROM information_schema.columns"
                " WHERE table_schema = :schema AND table_name = :name ORDER BY ordinal_position"
            ),
            where,
        )
        primary_key = sa.inspect(connection).get_pk_constraint(name, schema)
        jobs = scalars(
            "SELECT job_id FROM timescaledb_information.jobs"
            " WHERE hypertable_schema = :schema AND hypertable_name = :name"
        )
        return StoredDataTable(
            columns={name: data_type for name, data_type in columns},
            primary_key=primary_key["constrained_columns"],
            chunk_interval=intervals[0],
            jobs=len(jobs),
        )


def test_a_created_ticker_reads_back_as_defined_with_entity_types_as_codes() -> None:
    created = create_ticker(GENERATION)

    expected = Ticker(
        "FPOWERGEN",
        "Power generation",
        value_type="float",
        time_axis_mode="single",
        data_table="generation",
        dimensions=(
            EntityDimension("power_plant", "site"),
            ValueDimension("fuel"),
            ValueDimension("scenario"),
        ),
        description="Hourly generation by plant, fuel and scenario",
        unit="MWh",
    )
    assert created == expected
    assert get_ticker("FPOWERGEN") == expected


def test_tickers_of_every_value_type_on_either_time_axis_are_listed_by_code() -> None:
    created = [
        Ticker(
            f"{value_type.upper()}_{time_axis_mode.upper()}",
            f"A {time_axis_mode}-axis {value_type} ticker",
            value_type=value_type,
            time_axis_mode=time_axis_mode,
            data_table=f"{value_type}_{time_axis_mode}",
            dimensions=(EntityDimension("site", "site"), ValueDimension("scenario")),
        )
        for value_type in VALUE_TYPES
        for time_axis_mode in TIME_AXIS_MODES
    ]
    for ticker in reversed(created):
        create_ticker(ticker)

    listed = tickers()

    assert [ticker.code for ticker in listed] == [
        "BOOL_DOUBLE",
        "BOOL_SINGLE",
        "FLOAT_DOUBLE",
        "FLOAT_SINGLE",
        "INT_DOUBLE",
        "INT_SINGLE",
        "NUMERIC_DOUBLE",
        "NUMERIC_SINGLE",
        "TEXT_DOUBLE",
        "TEXT_SINGLE",
    ]
    assert listed == sorted(created, key=lambda ticker: ticker.code)
    assert [get_ticker(ticker.code) for ticker in created] == created


def test_tickers_are_listed_a_page_at_a_time_after_a_code() -> None:
    codes = ["FÑUBLE", "Fdemand", "FPOWERGEN", "AB", "FDEMAND"]
    for code in codes:
        create_ticker(Ticker(code, f"Ticker {code}", "float", "single", "demand"))

    first = tickers(limit=2)
    second = tickers(after=first[-1].code, limit=2)
    last = tickers(after=second[-1].code, limit=2)

    # By code point, as Python sorts text, whatever the database's collation.
    assert [ticker.code for ticker in tickers()] == [
        "AB",
        "FDEMAND",
        "FPOWERGEN",
        "Fdemand",
        "FÑUBLE",
    ]
    assert [*first, *second, *last] == tickers()
    assert [len(first), len(second), len(last)] == [2, 2, 1]
    assert tickers(after="FÑUBLE") == []
    assert [ticker.code for ticker in tickers(after="E")] == [
        "FDEMAND",
        "FPOWERGEN",
        "Fdemand",
        "FÑUBLE",
    ]


def test_a_ticker_may_have_no_dimension_and_no_description_or_unit() -> None:
    demand = Ticker("FDEMAND", "National demand", "float", "single", "demand")

    assert create_ticker(demand) == demand
    assert get_ticker("FDEMAND") == Ticker(
        "FDEMAND", "National demand", "float", "single", "demand", (), "", ""
    )


def test_the_first_ticker_naming_a_data_table_creates_it_as_a_hypertable_with_the_chunk_interval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("COMBUPY_TIMESERIES_CHUNK_INTERVAL", "1 day 12 hours")
    registry = combupy.setup()
    assert stored_data_table(registry, "generation") is None

    create_ticker(GENERATION)

    assert stored_data_table(registry, "generation") == StoredDataTable(
        columns={
            "series_id": "bigint",
            "ref_ts": "timestamp with time zone",
            "value": "double precision",
        },
        primary_key=["series_id", "ref_ts"],
        chunk_interval=timedelta(days=1, hours=12),
        jobs=0,
    )


@pytest.mark.parametrize(
    ("value_type", "column_type"),
    [
        ("float", "double precision"),
        ("int", "bigint"),
        ("numeric", "numeric"),
        ("bool", "boolean"),
        ("text", "text"),
    ],
)
def test_a_double_axis_data_table_has_issue_ts_in_its_primary_key(
    registry: Registry, value_type: ValueType, column_type: str
) -> None:
    create_ticker(Ticker("FORECAST", "A forecast", value_type, "double", "forecasts"))

    assert stored_data_table(registry, "forecasts") == StoredDataTable(
        columns={
            "series_id": "bigint",
            "ref_ts": "timestamp with time zone",
            "issue_ts": "timestamp with time zone",
            "value": column_type,
        },
        primary_key=["series_id", "ref_ts", "issue_ts"],
        chunk_interval=timedelta(days=7),
        jobs=0,
    )


SPOT_PRICE = Ticker(
    "FSPOTPRICE",
    "Spot price",
    value_type="numeric",
    time_axis_mode="single",
    data_table="hourly_prices",
    dimensions=[ValueDimension("node")],
    unit="USD/MWh",
)
MARGINAL_COST = Ticker(
    "FMARGINALCOST",
    "Marginal cost",
    value_type="numeric",
    time_axis_mode="single",
    data_table="hourly_prices",
    dimensions=[ValueDimension("node"), ValueDimension("source")],
    unit="USD/MWh",
)


def test_a_second_ticker_of_the_same_kind_of_point_shares_the_data_table(
    registry: Registry,
) -> None:
    create_ticker(SPOT_PRICE)
    before = stored_data_table(registry, "hourly_prices")

    create_ticker(MARGINAL_COST)

    assert tickers() == [MARGINAL_COST, SPOT_PRICE]
    assert stored_data_table(registry, "hourly_prices") == before


@pytest.mark.parametrize(
    ("value_type", "time_axis_mode", "problems"),
    [
        (
            "float",
            "single",
            ["the data table hourly_prices holds numeric points, not float points"],
        ),
        (
            "numeric",
            "double",
            ["the data table hourly_prices holds single-axis points, not double-axis points"],
        ),
        (
            "text",
            "double",
            [
                "the data table hourly_prices holds numeric points, not text points",
                "the data table hourly_prices holds single-axis points, not double-axis points",
            ],
        ),
    ],
)
def test_a_ticker_naming_a_data_table_of_another_kind_of_point_is_refused(
    value_type: ValueType, time_axis_mode: TimeAxisMode, problems: list[str]
) -> None:
    create_ticker(SPOT_PRICE)
    other = dataclasses.replace(MARGINAL_COST, value_type=value_type, time_axis_mode=time_axis_mode)

    with pytest.raises(TickerError) as refused:
        create_ticker(other)

    assert refused.value.problems == problems
    assert str(refused.value) == "the ticker FMARGINALCOST is refused:" + "".join(
        f"\n  {problem}" for problem in problems
    )
    assert tickers() == [SPOT_PRICE]


def test_an_entity_dimension_naming_an_entity_type_the_catalog_lacks_is_refused(
    registry: Registry,
) -> None:
    plants = dataclasses.replace(
        GENERATION,
        dimensions=[EntityDimension("power_plant", "power_plant"), ValueDimension("fuel")],
    )

    with pytest.raises(TickerError) as refused:
        create_ticker(plants)

    assert refused.value.problems == [
        "the dimension power_plant: there is no entity type power_plant"
    ]
    assert tickers() == []
    assert stored_data_table(registry, "generation") is None


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"code": "F POWER"}, "the code must be some text without spaces, not 'F POWER'"),
        ({"code": ""}, "the code must be some text without spaces, not ''"),
        ({"name": " "}, "the name can't be empty"),
        (
            {"value_type": "double"},
            "the value type must be float, int, numeric, bool or text, not 'double'",
        ),
        ({"time_axis_mode": "triple"}, "the time axis mode must be single or double, not 'triple'"),
        (
            {"data_table": "Generation"},
            "the data table must be named in lower-case letters, digits and underscores, starting"
            " with a letter, in at most 63 characters, not 'Generation'",
        ),
        (
            {"data_table": "g" * 64},
            "the data table must be named in lower-case letters, digits and underscores, starting"
            f" with a letter, in at most 63 characters, not {'g' * 64!r}",
        ),
        (
            {"data_table": "series"},
            "the data table can't be named series: ticker, ticker_dimension, series,"
            " series_entity and alembic_version are taken",
        ),
        (
            {"dimensions": [ValueDimension("fuel"), ValueDimension("fuel")]},
            "the dimension fuel is given more than once",
        ),
        (
            {"dimensions": [ValueDimension("power plant")]},
            "the dimension power plant must be named in lower-case letters, digits and"
            " underscores, starting with a letter, in at most 63 characters, not 'power plant'",
        ),
        (
            {"dimensions": [ValueDimension("value")]},
            "the dimension value can't be named value: series_id, ref_ts, issue_ts and value"
            " are taken",
        ),
    ],
)
def test_a_wrong_definition_is_refused(changes: dict[str, object], problem: str) -> None:
    with pytest.raises(TickerError) as refused:
        create_ticker(dataclasses.replace(GENERATION, **changes))  # type: ignore[arg-type]

    assert refused.value.problems == [problem]
    assert tickers() == []


def test_a_wrong_definition_is_refused_with_every_problem() -> None:
    wrong = Ticker(
        "FWRONG",
        "",
        value_type="float",
        time_axis_mode="single",
        data_table="ticker",
        dimensions=[EntityDimension("plant", "plant")],
    )

    with pytest.raises(TickerError) as refused:
        create_ticker(wrong)

    assert str(refused.value) == (
        "the ticker FWRONG is refused:\n"
        "  the name can't be empty\n"
        "  the data table can't be named ticker: ticker, ticker_dimension, series, series_entity"
        " and alembic_version are taken\n"
        "  the dimension plant: there is no entity type plant"
    )


def test_a_ticker_naming_a_table_of_the_time_series_schema_that_is_no_data_table_is_refused(
    registry: Registry,
) -> None:
    schema = registry.settings.TIMESERIES_SCHEMA
    with registry.engine.begin() as connection:
        connection.execute(sa.text(f'CREATE TABLE "{schema}".notes (note text)'))

    with pytest.raises(TickerError) as refused:
        create_ticker(dataclasses.replace(GENERATION, data_table="notes"))

    assert refused.value.problems == [
        "the time-series schema has a table notes that isn't a data table"
    ]


def test_a_second_ticker_with_the_same_code_is_refused(registry: Registry) -> None:
    create_ticker(GENERATION)

    with pytest.raises(TickerError) as refused:
        create_ticker(dataclasses.replace(GENERATION, name="Generation", data_table="gen"))

    assert refused.value.problems == ["there is a ticker with this code already"]
    assert [ticker.name for ticker in tickers()] == ["Power generation"]
    assert stored_data_table(registry, "gen") is None


def test_edits_to_a_tickers_name_description_and_unit_show_in_its_definition() -> None:
    created = create_ticker(GENERATION)

    edited = update_ticker(
        "FPOWERGEN", name="Gross generation", description="Gross, at the terminals", unit="GWh"
    )

    expected = dataclasses.replace(
        created, name="Gross generation", description="Gross, at the terminals", unit="GWh"
    )
    assert edited == expected
    assert get_ticker("FPOWERGEN") == expected


def test_an_edit_changes_only_the_labels_it_gives() -> None:
    created = create_ticker(GENERATION)

    update_ticker("FPOWERGEN", unit="GWh")
    update_ticker("FPOWERGEN", description="")

    assert get_ticker("FPOWERGEN") == dataclasses.replace(created, description="", unit="GWh")


def test_an_edit_leaving_a_ticker_without_a_name_is_refused() -> None:
    created = create_ticker(GENERATION)

    with pytest.raises(TickerError) as refused:
        update_ticker("FPOWERGEN", name="", unit="GWh")

    assert str(refused.value) == "the ticker FPOWERGEN is refused:\n  the name can't be empty"
    assert get_ticker("FPOWERGEN") == created


def test_reading_or_editing_a_ticker_that_does_not_exist_is_refused() -> None:
    create_ticker(GENERATION)

    with pytest.raises(LookupError, match="there is no ticker FPOWER"):
        get_ticker("FPOWER")
    with pytest.raises(LookupError, match="there is no ticker FPOWER"):
        update_ticker("FPOWER", unit="GWh")


def in_another_session[T](registry: Registry, call: Callable[[], T]) -> Future[T]:
    """Start `call` in a thread of its own, and return once it waits for a lock."""
    executor = ThreadPoolExecutor(max_workers=1)
    future = executor.submit(call)
    executor.shutdown(wait=False)
    deadline = time.monotonic() + 10
    with registry.engine.connect() as connection:
        while not connection.execute(
            sa.text("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted")
        ).scalar_one():
            assert not future.done(), future.result()
            assert time.monotonic() < deadline, "it never waited for a lock"
            time.sleep(0.05)
            connection.rollback()
    return future


def test_a_ticker_created_while_another_session_creates_it_is_refused_once_that_one_commits(
    registry: Registry,
) -> None:
    with registry.engine.begin() as connection:
        TickerStore(connection, registry).create(GENERATION)
        second = in_another_session(
            registry, lambda: create_ticker(dataclasses.replace(GENERATION, data_table="gen"))
        )

    with pytest.raises(TickerError) as refused:
        second.result(timeout=10)
    assert refused.value.problems == ["there is a ticker with this code already"]


def test_a_data_table_created_while_another_session_creates_it_is_checked_once_that_one_commits(
    registry: Registry,
) -> None:
    with registry.engine.begin() as connection:
        TickerStore(connection, registry).create(SPOT_PRICE)
        other = dataclasses.replace(MARGINAL_COST, value_type="float")
        second = in_another_session(registry, lambda: create_ticker(other))

    with pytest.raises(TickerError) as refused:
        second.result(timeout=10)
    assert refused.value.problems == [
        "the data table hourly_prices holds numeric points, not float points"
    ]


def test_an_edit_waits_for_another_sessions_change_to_the_ticker(registry: Registry) -> None:
    create_ticker(GENERATION)

    with registry.engine.begin() as connection:
        store = TickerStore(connection, registry)
        store.update("FPOWERGEN", {"unit": "GWh"})
        second = in_another_session(
            registry, lambda: update_ticker("FPOWERGEN", description="Gross")
        )
        store.update("FPOWERGEN", {"name": "Gross generation"})

    assert second.result(timeout=10) == dataclasses.replace(
        GENERATION.normalized(), name="Gross generation", description="Gross", unit="GWh"
    )
