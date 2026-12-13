"""Resample: an analyst turns hourly points into buckets of `ref_ts`, such as daily totals, after
the dimension operations and before pivot.

The story is the hourly generation of the plants in `tests.test_points`, in America/Santiago. In
2026, Santiago's clocks go back at the end of April 4, a day of 25 hours, and forward at the start
of September 6, a day of 23 hours that starts at 01:00, since its midnight doesn't exist.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time, timedelta

import pytest

from combupy.registry import Registry
from combupy.timeseries import (
    Keep,
    Pivot,
    Query,
    Reduce,
    Resample,
    Values,
    query,
    read_points,
    write_points,
)
from tests.test_points import SANTIAGO, plants, point

__all__ = ["plants"]  # The fixture, imported for pytest to find here.

pytestmark = pytest.mark.usefixtures("plants")


def hours(start: date, until: date) -> list[datetime]:
    """Every hour from local midnight on `start` until local midnight on `until`, in Santiago."""
    first = datetime.combine(start, time(), SANTIAGO).astimezone(UTC)
    last = datetime.combine(until, time(), SANTIAGO).astimezone(UTC)
    return [first + timedelta(hours=n) for n in range((last - first) // timedelta(hours=1))]


def local(day: date, hour: int = 0) -> datetime:
    """An hour of `day` in Santiago."""
    return datetime.combine(day, time(hour), SANTIAGO)


def test_hourly_points_resampled_into_daily_sums_give_days_of_23_and_25_hours_across_dst() -> None:
    write_points(
        "FPOWERGEN",
        [
            point("cl.site.s", "diesel", ref_ts, 1.0)
            for ref_ts in [
                *hours(date(2026, 4, 3), date(2026, 4, 6)),
                *hours(date(2026, 9, 5), date(2026, 9, 8)),
            ]
        ],
    )

    rows = (
        query("FPOWERGEN")
        .filter(power_plant="cl.site.s", fuel="diesel", scenario="avg")
        .resample("1 day", "sum")
        .rows()
    )

    assert [(row["ref_ts"], row["value"]) for row in rows] == [
        (local(date(2026, 4, 3)), 24.0),
        (local(date(2026, 4, 4)), 25.0),  # The clocks go back at its end.
        (local(date(2026, 4, 5)), 24.0),
        (local(date(2026, 9, 5)), 24.0),
        (local(date(2026, 9, 6), 1), 23.0),  # Its local midnight doesn't exist.
        (local(date(2026, 9, 7)), 24.0),
    ]


def test_one_query_reduces_the_fuels_then_resamples_them_into_daily_totals() -> None:
    hourly = {"diesel": 1.0, "fuel_oil": 10.0, "coal": 100.0}
    write_points(
        "FPOWERGEN",
        [
            point("cl.site.s", fuel, ref_ts, value)
            for fuel, value in hourly.items()
            # Every hour of January 1, then the first 12 hours of January 2.
            for ref_ts in hours(date(2026, 1, 1), date(2026, 1, 3))[:36]
        ],
    )

    rows = (
        query("FPOWERGEN")
        .filter(power_plant="cl.site.s", scenario="avg")
        .reduce("sum", "fuel", include=["diesel", "fuel_oil"])
        .resample("1 day", "sum")
        .rows()
    )

    of_site_s = {"power_plant": "cl.site.s", "scenario": "avg"}
    assert rows == [
        of_site_s | {"ref_ts": local(date(2026, 1, 1)), "value": 24 * 11.0},
        of_site_s | {"ref_ts": local(date(2026, 1, 2)), "value": 12 * 11.0},
    ]


def test_resampling_aggregates_the_points_that_the_dimension_operations_give() -> None:
    peaks = {"diesel": (0, 10.0, 1.0), "fuel_oil": (1, 20.0, 2.0)}
    write_points(
        "FPOWERGEN",
        [
            point("cl.site.s", fuel, ref_ts, peak if hour == peak_hour else otherwise)
            for fuel, (peak_hour, peak, otherwise) in peaks.items()
            for hour, ref_ts in enumerate(hours(date(2026, 1, 1), date(2026, 1, 2)))
        ],
    )

    [row] = (
        query("FPOWERGEN")
        .filter(power_plant="cl.site.s", scenario="avg")
        .reduce("sum", "fuel")
        .resample("1 day", "max")
        .rows()
    )

    # The largest hourly sum of the fuels (20 + 1 at 01:00), not the sum of their peaks.
    assert row["value"] == 21.0


@pytest.fixture
def two_days(plants: Registry) -> None:
    """Site S's hourly generation on January 1 and 2: 1 of diesel, 10 of fuel oil and 100 of
    coal each hour, and 2 of diesel in the p90 scenario."""
    hourly = {
        ("diesel", "avg"): 1.0,
        ("fuel_oil", "avg"): 10.0,
        ("coal", "avg"): 100.0,
        ("diesel", "p90"): 2.0,
    }
    write_points(
        "FPOWERGEN",
        [
            point("cl.site.s", fuel, ref_ts, value, scenario)
            for (fuel, scenario), value in hourly.items()
            for ref_ts in hours(date(2026, 1, 1), date(2026, 1, 3))
        ],
    )


@pytest.mark.usefixtures("two_days")
def test_resampling_a_pivoted_query_gives_a_column_per_value_and_a_row_per_bucket() -> None:
    result = (
        query("FPOWERGEN")
        .filter(power_plant="cl.site.s")
        .pivot("fuel", "scenario")
        .resample("1 day", "sum")
        .read()
    )

    assert result.names == (
        "power_plant",
        "ref_ts",
        "coal|avg",
        "diesel|avg",
        "diesel|p90",
        "fuel_oil|avg",
    )
    assert result.records == [
        ("cl.site.s", local(date(2026, 1, 1)), 2400.0, 24.0, 48.0, 240.0),
        ("cl.site.s", local(date(2026, 1, 2)), 2400.0, 24.0, 48.0, 240.0),
    ]
    assert result.columns == {
        "coal|avg": {"fuel": "coal", "scenario": "avg"},
        "diesel|avg": {"fuel": "diesel", "scenario": "avg"},
        "diesel|p90": {"fuel": "diesel", "scenario": "p90"},
        "fuel_oil|avg": {"fuel": "fuel_oil", "scenario": "avg"},
    }


@pytest.mark.usefixtures("two_days")
def test_a_resampling_query_built_in_python_and_parsed_from_json_is_one_model_with_one_result() -> (
    None
):
    built = (
        query("FPOWERGEN")
        .keep("power_plant")
        .reduce("sum", "fuel", exclude="coal")
        .pivot("scenario")
        .resample("1 day", "mean")
    )
    parsed = Query.model_validate_json(
        json.dumps(
            {
                "ticker": "FPOWERGEN",
                "dimensions": {
                    "power_plant": "keep",
                    "fuel": {"reduce": "sum", "exclude": "coal"},
                    "scenario": "pivot",
                },
                "resample": {"every": "1 day", "agg": "mean"},
            }
        )
    )
    by_hand = Query(
        ticker="FPOWERGEN",
        dimensions={
            "power_plant": Keep(keep=Values()),
            "fuel": Reduce(reduce="sum", exclude=("coal",)),
            "scenario": Pivot(pivot=Values()),
        },
        resample=Resample(every="1 day", agg="mean"),
    )

    assert built.model == parsed == by_hand
    assert Query.model_validate(parsed.model_dump(mode="json")) == parsed
    assert parsed.model_dump(mode="json", exclude_defaults=True)["resample"] == {
        "every": "1 day",
        "agg": "mean",
    }
    assert read_points(parsed) == built.read()
    assert built.read().records == [
        ("cl.site.s", local(date(2026, 1, 1)), 11.0, 2.0),
        ("cl.site.s", local(date(2026, 1, 2)), 11.0, 2.0),
    ]
