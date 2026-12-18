"""Reading a query in batches: a data engineer reads a range too large to hold at once, a batch of
records at a time, and gets the rows `read_points` reads for the same query, in the same order.

The story is the hourly generation of the plants in `tests.test_points`, over the first six hours
of January 1, 2026 in Santiago: site S burns diesel in two scenarios and coal, and site T burns
diesel, but its meter failed at 03:00, so that point is NULL.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest

import combupy
from combupy.registry import Registry
from combupy.timeseries import (
    PointCount,
    QueryBuilder,
    QueryError,
    count_points,
    query,
    read_batches,
    read_points,
    write_points,
)
from tests.test_points import at, plants, point

__all__ = ["plants"]  # The fixture, imported for pytest to find here.

pytestmark = pytest.mark.usefixtures("plants", "generation")

HOURS = range(6)


@pytest.fixture
def generation(plants: Registry) -> None:
    """Site S's and site T's generation over the first six hours of January 1."""
    write_points(
        "FPOWERGEN",
        [
            point(plant, fuel, at(1, hour), None if failed else base + hour, scenario)
            for plant, fuel, scenario, base in [
                ("cl.site.s", "diesel", "avg", 10.0),
                ("cl.site.s", "diesel", "p90", 20.0),
                ("cl.site.s", "coal", "avg", 100.0),
                ("cl.site.t", "diesel", "avg", 30.0),
            ]
            for hour in HOURS
            for failed in [(plant, hour) == ("cl.site.t", 3)]
        ],
    )


BATCH = 5
"""The size of a batch: smaller than every result read here."""

QUERIES = {
    "every point": query("FPOWERGEN").keep("power_plant", "fuel", "scenario"),
    "filter": query("FPOWERGEN").filter(power_plant="cl.site.s", fuel="diesel", scenario="avg"),
    "reduce": query("FPOWERGEN").filter(scenario="avg").reduce("sum", "power_plant").keep("fuel"),
    "resample": query("FPOWERGEN")
    .keep("power_plant", "fuel", "scenario")
    .resample("2 hours", "max"),
    "pivot": query("FPOWERGEN").keep("power_plant").pivot("fuel", "scenario"),
    "pivot every dimension": query("FPOWERGEN").pivot("power_plant", "fuel", "scenario"),
    "pivot in another time zone": query("FPOWERGEN", time_zone="Asia/Tokyo")
    .filter(power_plant="cl.site.t")
    .pivot("fuel")
    .keep("scenario"),
}
"""Queries of the generation in the long format, and in the wide format."""


@pytest.mark.parametrize("built", QUERIES.values(), ids=QUERIES.keys())
def test_a_batched_read_gives_the_rows_read_points_reads_in_the_same_order(
    built: QueryBuilder,
) -> None:
    expected = read_points(built)

    with read_batches(built, size=BATCH) as result:
        rows = result.rows  # Known before the first batch, as the columns are.
        batches = list(result)

    assert len(expected.records) > BATCH
    assert rows == len(expected.records)
    assert [len(batch) for batch in batches[:-1]] == [BATCH] * (len(batches) - 1)
    assert 0 < len(batches[-1]) <= BATCH
    assert [record for batch in batches for record in batch] == list(expected.records)
    assert result.ticker == expected.ticker
    assert result.time_zone == expected.time_zone
    assert result.value_type == expected.value_type
    assert result.names == expected.names
    assert result.columns == expected.columns


@pytest.mark.parametrize("built", QUERIES.values(), ids=QUERIES.keys())
def test_a_count_gives_the_number_of_rows_read_points_reads_and_their_columns(
    built: QueryBuilder,
) -> None:
    expected = read_points(built)

    assert count_points(built) == PointCount(len(expected.records), expected.columns)


def test_a_pivoted_query_is_counted_by_its_rows_with_a_column_per_combination_of_values() -> None:
    counted = count_points(QUERIES["pivot"])

    assert counted == PointCount(
        12,  # Site S's six hours and site T's.
        {
            "coal|avg": {"fuel": "coal", "scenario": "avg"},
            "diesel|avg": {"fuel": "diesel", "scenario": "avg"},
            "diesel|p90": {"fuel": "diesel", "scenario": "p90"},
        },
    )
    assert count_points(QUERIES["filter"]) == PointCount(6, {})


def test_a_query_that_reads_nothing_counts_no_rows_and_has_no_batches() -> None:
    nothing = query("FPOWERGEN").keep("power_plant").pivot("fuel", "scenario").range("2027-01-01")

    with read_batches(nothing, size=BATCH) as result:
        batches = list(result)

    assert batches == []
    assert result.rows == 0
    assert result.names == ("power_plant", "ref_ts")
    assert result.columns == {}
    assert count_points(nothing) == PointCount(0, {})


READS: dict[str, Callable[[QueryBuilder], object]] = {
    "read_batches": read_batches,
    "count_points": count_points,
}
"""The reads that check a query before they read any point."""


@pytest.mark.parametrize("read", READS.values(), ids=READS.keys())
def test_an_unknown_ticker_is_looked_up_in_vain(read: Callable[[QueryBuilder], object]) -> None:
    with pytest.raises(LookupError) as raised:
        read(query("FNOTHING"))

    assert str(raised.value) == "there is no ticker FNOTHING"


@pytest.mark.parametrize("read", READS.values(), ids=READS.keys())
def test_a_query_is_refused_before_any_batch_as_read_points_refuses_it(
    read: Callable[[QueryBuilder], object],
) -> None:
    write_points("FPOWERGEN", [point("cl.solar_park.p", "ref_ts", at(1, 0), 3.0)])
    queries = [
        query("FPOWERGEN").keep("power_plant"),  # Every dimension needs an operation.
        query("FPOWERGEN")
        .reduce("sum", "power_plant")
        .keep("fuel", "scenario")
        .under("power_plant", "cl.region.atlantis", "geo_admin"),
        query("FPOWERGEN").filter(power_plant="cl.solar_park.p", scenario="avg").pivot("fuel"),
    ]

    for refused in queries:
        with pytest.raises(QueryError) as expected:
            read_points(refused)
        with pytest.raises(QueryError) as raised:
            read(refused)

        assert raised.value.problems == expected.value.problems


def test_a_batched_read_reads_the_points_as_they_were_when_it_started() -> None:
    pivot = QUERIES["pivot"]
    expected = read_points(pivot)

    with read_batches(pivot, size=BATCH) as result:
        write_points(
            "FPOWERGEN",
            [
                point("cl.site.t", "coal", at(1, 0), 1.0, scenario="p90"),
                point("cl.site.s", "diesel", at(1, 6), 16.0),
            ],
        )
        records = [record for batch in result for record in batch]

    assert records == list(expected.records)
    assert result.columns == expected.columns
    assert len(read_points(pivot).records) == len(records) + 1


@pytest.fixture
def one_connection(plants: Registry, monkeypatch: pytest.MonkeyPatch) -> None:
    """A pool of one connection to the database, which a read waits a second for at most."""
    monkeypatch.setenv("COMBUPY_DATABASE_POOL_SIZE", "1")
    monkeypatch.setenv("COMBUPY_DATABASE_POOL_MAX_OVERFLOW", "0")
    monkeypatch.setenv("COMBUPY_DATABASE_POOL_TIMEOUT", "1")
    combupy.setup()


@pytest.mark.usefixtures("one_connection")
@pytest.mark.filterwarnings("error")  # Such as psycopg's, for a cursor left to the collector.
def test_a_batched_read_gives_its_connection_back_when_it_is_closed_or_fails() -> None:
    every_point = QUERIES["every point"]

    with read_batches(every_point, size=BATCH) as result:
        first = next(iter(result))  # Read no further.
    with pytest.raises(RuntimeError), read_batches(every_point, size=BATCH) as result:
        raise RuntimeError("the loader stops")
    result = read_batches(every_point, size=BATCH)
    result.close()
    result.close()
    with pytest.raises(QueryError):
        read_batches(query("FPOWERGEN").keep("power_plant"), size=BATCH)

    assert first == list(read_points(every_point).records[:BATCH])


@pytest.mark.parametrize("size", [0, -1, 2.5, True])
def test_a_batch_holds_a_whole_number_of_records_above_zero(size: int) -> None:
    with pytest.raises(ValueError, match="is not a whole number above zero") as raised:
        read_batches(QUERIES["filter"], size=size)

    assert str(raised.value) == f"{size!r} is not a whole number above zero"
