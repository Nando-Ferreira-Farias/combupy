"""Resample: an analyst turns hourly points into buckets of `ref_ts`, such as daily totals, after
the dimension operations and before pivot.

The story is the hourly generation of the plants in `tests.test_points`, in America/Santiago. In
2026, Santiago's clocks go back at the end of April 4, a day of 25 hours, and forward at the start
of September 6, a day of 23 hours that starts at 01:00, since its midnight doesn't exist. Site S's
solar forecast, a double-axis ticker, is resampled run by run, or as known at an instant.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time, timedelta

import pytest
from pydantic import ValidationError

from combupy.registry import Registry
from combupy.timeseries import (
    Aggregation,
    EntityDimension,
    Keep,
    Pivot,
    Query,
    QueryError,
    Reduce,
    Resample,
    Ticker,
    ValueDimension,
    Values,
    ValueType,
    create_ticker,
    query,
    read_points,
    write_points,
)
from tests.test_points import SANTIAGO, plants, point, statements_of
from tests.testproject.models import Site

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


def test_a_resampling_of_the_wrong_shape_is_refused_with_every_mistake() -> None:
    def mistakes(resample: object) -> list[tuple[object, str]]:
        with pytest.raises(ValidationError) as refused:
            Query.model_validate({"ticker": "FPOWERGEN", "resample": resample})
        return [(error["loc"], error["msg"]) for error in refused.value.errors()]

    assert mistakes({"every": "1 fortnight", "agg": "median"}) == [
        (
            ("resample", "every"),
            "'1 fortnight' is not a length of time in minutes, hours, days, weeks, months or"
            " years, such as 1 day",
        ),
        (("resample", "agg"), "Input should be 'sum', 'mean', 'min', 'max' or 'count'"),
    ]
    assert mistakes({"every": "P1D", "agg": "sum", "origin": "2026-01-01"}) == [
        (
            ("resample", "every"),
            "'P1D' is not a length of time in minutes, hours, days, weeks, months or years,"
            " such as 1 day",
        ),
        (("resample", "origin"), "Extra inputs are not permitted"),
    ]
    assert mistakes({"every": "0 days 0 hours", "agg": "sum"}) == [
        (("resample", "every"), "buckets need a length above 0, not '0 days 0 hours'"),
    ]
    assert mistakes({"every": "1 month 15 days", "agg": "sum"}) == [
        (
            ("resample", "every"),
            "buckets of months or years can't add weeks, days, hours or minutes, as"
            " '1 month 15 days' does",
        ),
    ]
    assert mistakes({"every": 1, "agg": "sum"}) == [
        (("resample", "every"), "Input should be a valid string"),
    ]
    assert mistakes("1 day") == [
        (("resample",), "Input should be a valid dictionary or instance of Resample"),
    ]
    assert mistakes({"agg": "sum"}) == [(("resample", "every"), "Field required")]


def test_the_builder_refuses_a_resampling_mistake_where_it_is_made() -> None:
    with pytest.raises(ValidationError, match="'daily' is not a length of time"):
        query("FPOWERGEN").resample("daily", "sum")


@pytest.mark.parametrize("value_type", ["bool", "text"])
def test_resampling_a_ticker_whose_values_are_not_numbers_is_refused_with_every_problem(
    value_type: ValueType,
) -> None:
    create_ticker(
        Ticker(
            "FSTATUS",
            "Plant status",
            value_type,
            "single",
            f"status_{value_type}",
            dimensions=[EntityDimension("power_plant", Site), ValueDimension("source")],
        )
    )

    with pytest.raises(QueryError) as refused:
        query("FSTATUS").keep("power_plant").resample("1 day", "count").rows()

    assert refused.value.problems == [
        "every dimension needs an operation, and the dimension source has none",
        f"FSTATUS can't be resampled, since it holds {value_type} values, not numbers",
    ]


@pytest.mark.parametrize(
    ("aggregation", "first_day"),
    [("sum", 5.0), ("mean", 5.0), ("min", 5.0), ("max", 5.0), ("count", 1)],
)
def test_resampling_ignores_null_points_and_a_bucket_of_only_null_points_reads_null(
    aggregation: Aggregation, first_day: object
) -> None:
    write_points(
        "FPOWERGEN",
        [
            point("cl.site.t", "diesel", local(date(2026, 1, day), hour), value)
            for day, hour, value in [(1, 0, 5.0), (1, 1, None), (2, 0, None), (2, 1, None)]
        ],
    )

    rows = (
        query("FPOWERGEN")
        .filter(power_plant="cl.site.t", fuel="diesel", scenario="avg")
        .resample("1 day", aggregation)
        .rows()
    )

    assert [row["value"] for row in rows] == [first_day, None]


@pytest.mark.parametrize(
    ("aggregation", "value"),
    [("sum", 3), ("mean", 1.5), ("min", 1), ("max", 2), ("count", 2)],
)
def test_an_int_tickers_values_resample_to_ints_but_for_their_mean_which_is_a_float(
    aggregation: Aggregation, value: object
) -> None:
    create_ticker(
        Ticker(
            "FUNITS", "Units online", "int", "single", "units", dimensions=[ValueDimension("block")]
        )
    )
    write_points(
        "FUNITS",
        [
            {"block": "a", "ref_ts": local(date(2026, 1, 1), 0), "value": 1},
            {"block": "a", "ref_ts": local(date(2026, 1, 1), 1), "value": 2},
        ],
    )

    [row] = query("FUNITS").keep("block").resample("1 day", aggregation).rows()

    assert row == {"block": "a", "ref_ts": local(date(2026, 1, 1)), "value": value}
    assert type(row["value"]) is type(value)


@pytest.mark.usefixtures("two_days")
def test_buckets_start_at_midnight_in_the_querys_time_zone() -> None:
    rows = (
        query("FPOWERGEN", time_zone="UTC")
        .filter(power_plant="cl.site.s", fuel="diesel", scenario="avg")
        .resample("1 day", "count")
        .rows()
    )

    # Santiago's January 1 starts at 03:00 UTC.
    assert [(row["ref_ts"], row["value"]) for row in rows] == [
        (datetime(2026, 1, 1, tzinfo=UTC), 21),
        (datetime(2026, 1, 2, tzinfo=UTC), 24),
        (datetime(2026, 1, 3, tzinfo=UTC), 3),
    ]
    assert rows[0]["ref_ts"].utcoffset() == timedelta(0)


@pytest.mark.parametrize(
    ("every", "buckets"),
    [
        # The hour that the clocks repeat on April 4 is an hour of its own.
        ("1 hour", [(ref_ts, 1) for ref_ts in hours(date(2026, 4, 3), date(2026, 4, 6))]),
        ("1 week", [(local(date(2026, 3, 30)), 73)]),  # A Monday.
        ("1 month", [(local(date(2026, 4, 1)), 73)]),
    ],
)
def test_buckets_of_hours_weeks_or_months_follow_the_local_calendar_across_dst(
    every: str, buckets: list[tuple[datetime, int]]
) -> None:
    write_points(
        "FPOWERGEN",
        [
            point("cl.site.s", "diesel", ref_ts, 1.0)
            for ref_ts in hours(date(2026, 4, 3), date(2026, 4, 6))
        ],
    )

    rows = (
        query("FPOWERGEN")
        .filter(power_plant="cl.site.s", fuel="diesel", scenario="avg")
        .resample(every, "count")
        .rows()
    )

    # In UTC: Python never finds a local time that the clocks repeat equal to an instant in
    # another zone.
    assert [(row["ref_ts"].astimezone(UTC), row["value"]) for row in rows] == buckets


@pytest.mark.usefixtures("two_days")
def test_a_query_that_reduces_resamples_and_pivots_reads_in_one_sql_statement(
    plants: Registry,
) -> None:
    filtered = query("FPOWERGEN").filter(power_plant="cl.site.s", fuel="coal", scenario="avg")
    resampled = (
        query("FPOWERGEN")
        .reduce("sum", "power_plant")
        .keep("scenario")
        .pivot("fuel")
        .resample("1 day", "sum")
    )

    assert len(statements_of(plants, resampled.rows)) == len(statements_of(plants, filtered.rows))
    assert len(resampled.rows()) == 4  # A row per scenario and day.


JANUARY_2, JANUARY_3 = date(2026, 1, 2), date(2026, 1, 3)
RUN_1, RUN_2 = local(date(2026, 1, 1), 6), local(JANUARY_2, 6)
"""The forecast runs, issued at 06:00 on January 1 and 2."""


@pytest.fixture
def two_runs(plants: Registry) -> None:
    """Site S's solar forecast, a double-axis ticker, run at 06:00 on January 1 and 2 for the
    next hours at 00:00 and 12:00."""
    create_ticker(
        Ticker(
            "FSOLARFC",
            "Solar generation forecast",
            "float",
            "double",
            "solar_forecast",
            dimensions=[EntityDimension("power_plant", Site)],
        )
    )
    write_points(
        "FSOLARFC",
        [
            {"power_plant": "cl.site.s", "ref_ts": ref_ts, "issue_ts": issue_ts, "value": value}
            for issue_ts, ref_ts, value in [
                (RUN_1, local(JANUARY_2, 0), 100.0),
                (RUN_1, local(JANUARY_2, 12), 110.0),
                (RUN_1, local(JANUARY_3, 0), 120.0),
                (RUN_2, local(JANUARY_2, 12), 111.0),
                (RUN_2, local(JANUARY_3, 0), 121.0),
                (RUN_2, local(JANUARY_3, 12), 131.0),
            ]
        ],
    )


@pytest.mark.usefixtures("two_runs")
def test_every_issue_resampled_into_daily_sums_gives_each_runs_daily_total() -> None:
    rows = (
        query("FSOLARFC")
        .all_issues()
        .filter(power_plant="cl.site.s")
        .resample("1 day", "sum")
        .rows()
    )

    assert [(row["ref_ts"], row["issue_ts"], row["value"]) for row in rows] == [
        (local(JANUARY_2), RUN_1, 210.0),
        (local(JANUARY_2), RUN_2, 111.0),
        (local(JANUARY_3), RUN_1, 120.0),
        (local(JANUARY_3), RUN_2, 252.0),
    ]
    assert list(rows[0]) == ["power_plant", "ref_ts", "issue_ts", "value"]


@pytest.mark.usefixtures("two_runs")
def test_the_forecast_known_at_an_instant_is_resampled_from_the_points_current_then() -> None:
    rows = (
        query("FSOLARFC")
        .known_at(RUN_2)
        .filter(power_plant="cl.site.s")
        .resample("1 day", "sum")
        .rows()
    )

    # January 2's 00:00 from the first run, and every later hour from the second.
    assert rows == [
        {"power_plant": "cl.site.s", "ref_ts": local(JANUARY_2), "value": 211.0},
        {"power_plant": "cl.site.s", "ref_ts": local(JANUARY_3), "value": 252.0},
    ]
