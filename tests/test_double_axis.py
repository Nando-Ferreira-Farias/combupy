"""Double-axis tickers: a data engineer writes each issue of a forecast or a revision as a point of
its own, by `issue_ts`, and an analyst reads them known at an instant, at one issue, or all of
them.

The story is a solar generation forecast by plant, run every morning at 06:00 in
America/Santiago for the next days, and a national demand figure, published and later revised.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime

import pandas as pd
import pytest
from pydantic import ValidationError

import combupy
from combupy.registry import Registry
from combupy.sync import Claim, Dataset, DesiredState, sync
from combupy.timeseries import (
    EntityDimension,
    PointError,
    Query,
    QueryBuilder,
    QueryError,
    Ticker,
    create_ticker,
    query,
    read_points,
    write_points,
)
from tests.test_points import SANTIAGO, at
from tests.testproject.models import Site

FORECAST = Ticker(
    "FSOLARFC",
    "Solar generation forecast",
    value_type="float",
    time_axis_mode="double",
    data_table="solar_forecast",
    dimensions=[EntityDimension("power_plant", Site)],
    unit="MWh",
)


@pytest.fixture
def forecasts(timeseries: str, registry: Registry, monkeypatch: pytest.MonkeyPatch) -> Registry:
    """The solar forecast ticker, with sites S and T claimed, and plain dates read in
    America/Santiago."""
    monkeypatch.setenv("COMBUPY_TIME_ZONE", "America/Santiago")
    registry = combupy.setup()
    sync(
        DesiredState(
            Dataset("test.sample", kind="curated"),
            claims=[Claim("cl.site.s", Site, "Site S"), Claim("cl.site.t", Site, "Site T")],
        )
    )
    create_ticker(FORECAST)
    return registry


pytestmark = pytest.mark.usefixtures("forecasts")


def forecast(ref_ts: datetime, issue_ts: datetime, value: object) -> dict[str, object]:
    """A row of site S's solar forecast, as a loader writes it."""
    return {"power_plant": "cl.site.s", "ref_ts": ref_ts, "issue_ts": issue_ts, "value": value}


RUN_1, RUN_2, RUN_3 = at(1, 6), at(2, 6), at(3, 6)
"""The forecast runs, issued at 06:00 on January 1, 2 and 3."""


@pytest.fixture
def three_runs(forecasts: Registry) -> None:
    """Three runs of site S's forecast, each for the next hours at 00:00 and 12:00."""
    write_points(
        "FSOLARFC",
        [
            forecast(at(2, 0), RUN_1, 100.0),
            forecast(at(2, 12), RUN_1, 110.0),
            forecast(at(3, 0), RUN_1, 120.0),
            forecast(at(2, 12), RUN_2, 111.0),
            forecast(at(3, 0), RUN_2, 121.0),
            forecast(at(3, 12), RUN_2, 131.0),
            forecast(at(3, 12), RUN_3, 132.0),
            forecast(at(4, 0), RUN_3, 142.0),
        ],
    )


@pytest.mark.usefixtures("three_runs")
def test_every_issue_is_a_point_of_its_own_read_with_issue_ts_as_a_column() -> None:
    rows = query("FSOLARFC").all_issues().filter(power_plant="cl.site.s").rows()

    assert rows == [
        forecast(at(2, 0), RUN_1, 100.0),
        forecast(at(2, 12), RUN_1, 110.0),
        forecast(at(2, 12), RUN_2, 111.0),
        forecast(at(3, 0), RUN_1, 120.0),
        forecast(at(3, 0), RUN_2, 121.0),
        forecast(at(3, 12), RUN_2, 131.0),
        forecast(at(3, 12), RUN_3, 132.0),
        forecast(at(4, 0), RUN_3, 142.0),
    ]
    assert list(rows[0]) == ["power_plant", "ref_ts", "issue_ts", "value"]
    assert rows[0]["issue_ts"].tzinfo == SANTIAGO


def site_s(built: QueryBuilder) -> list[tuple[datetime, object]]:
    """The `ref_ts` and value of each of site S's points that `built` reads."""
    return [(row["ref_ts"], row["value"]) for row in built.filter(power_plant="cl.site.s").rows()]


@pytest.mark.usefixtures("three_runs")
def test_known_at_an_instant_reads_the_forecast_current_then() -> None:
    known_at = query("FSOLARFC").known_at

    assert site_s(known_at(at(1, 5))) == []
    assert site_s(known_at(RUN_1)) == [(at(2, 0), 100.0), (at(2, 12), 110.0), (at(3, 0), 120.0)]
    assert site_s(known_at(at(2, 12))) == [
        (at(2, 0), 100.0),
        (at(2, 12), 111.0),
        (at(3, 0), 121.0),
        (at(3, 12), 131.0),
    ]
    assert site_s(known_at(at(3, 6))) == [
        (at(2, 0), 100.0),
        (at(2, 12), 111.0),
        (at(3, 0), 121.0),
        (at(3, 12), 132.0),
        (at(4, 0), 142.0),
    ]


@pytest.mark.usefixtures("three_runs")
def test_known_at_now_is_the_default_and_reads_the_latest_issues() -> None:
    latest = [
        (at(2, 0), 100.0),
        (at(2, 12), 111.0),
        (at(3, 0), 121.0),
        (at(3, 12), 132.0),
        (at(4, 0), 142.0),
    ]

    assert site_s(query("FSOLARFC")) == latest
    assert site_s(query("FSOLARFC").known_at()) == latest
    rows = query("FSOLARFC").filter(power_plant="cl.site.s").rows()
    assert list(rows[0]) == ["power_plant", "ref_ts", "value"]


@pytest.mark.usefixtures("three_runs")
def test_at_an_issue_reads_that_run_only() -> None:
    assert site_s(query("FSOLARFC").issued_at(RUN_2)) == [
        (at(2, 12), 111.0),
        (at(3, 0), 121.0),
        (at(3, 12), 131.0),
    ]
    assert site_s(query("FSOLARFC").issued_at(at(2, 7))) == []


DEMAND = Ticker("FDEMAND", "National demand", "float", "double", "demand", unit="GWh")

PUBLISHED, REVISED = at(2, 9), at(15, 9)
"""January 1's demand is published on January 2, then revised on January 15."""


def demand(built: QueryBuilder) -> list[object]:
    """The values of the demand on January 1 that `built` reads."""
    return [row["value"] for row in built.rows()]


def test_a_revision_wins_known_at_now_while_the_first_figure_stays_readable() -> None:
    create_ticker(DEMAND)
    write_points(
        "FDEMAND",
        [
            {"ref_ts": at(1, 0), "issue_ts": PUBLISHED, "value": 210.0},
            {"ref_ts": at(1, 0), "issue_ts": REVISED, "value": 214.5},
        ],
    )

    assert demand(query("FDEMAND")) == [214.5]
    assert demand(query("FDEMAND").known_at(at(10, 0))) == [210.0]
    assert demand(query("FDEMAND").known_at(at(1, 12))) == []


def test_rewriting_an_issue_replaces_its_value_and_leaves_the_other_issues() -> None:
    create_ticker(DEMAND)
    write_points(
        "FDEMAND",
        [
            {"ref_ts": at(1, 0), "issue_ts": PUBLISHED, "value": 210.0},
            {"ref_ts": at(1, 0), "issue_ts": REVISED, "value": 214.5},
        ],
    )

    write_points("FDEMAND", [{"ref_ts": at(1, 0), "issue_ts": PUBLISHED, "value": 211.0}])

    assert query("FDEMAND").all_issues().rows() == [
        {"ref_ts": at(1, 0), "issue_ts": PUBLISHED, "value": 211.0},
        {"ref_ts": at(1, 0), "issue_ts": REVISED, "value": 214.5},
    ]


def test_an_issue_after_now_is_not_known_yet() -> None:
    create_ticker(DEMAND)
    next_century = datetime(2100, 1, 1, tzinfo=SANTIAGO)
    write_points(
        "FDEMAND",
        [
            {"ref_ts": at(1, 0), "issue_ts": PUBLISHED, "value": 210.0},
            {"ref_ts": at(1, 0), "issue_ts": next_century, "value": 999.0},
        ],
    )

    assert demand(query("FDEMAND")) == [210.0]
    assert demand(query("FDEMAND").known_at(next_century)) == [999.0]


GENERATION = Ticker(
    "FSOLAR",
    "Solar generation",
    value_type="float",
    time_axis_mode="single",
    data_table="solar",
    dimensions=[EntityDimension("power_plant", Site)],
    unit="MWh",
)


def test_a_point_without_issue_ts_refuses_the_whole_write_on_a_double_axis() -> None:
    without_issue_ts = {"power_plant": "cl.site.s", "ref_ts": at(2, 12), "value": 1.0}

    with pytest.raises(PointError) as refused:
        write_points(
            "FSOLARFC",
            [
                forecast(at(2, 0), RUN_1, 100.0),
                without_issue_ts,
                forecast(at(2, 0), RUN_2, None) | {"issue_ts": None},
            ],
        )

    assert refused.value.problems == ["row 2: the column issue_ts is missing"]
    assert query("FSOLARFC").all_issues().filter(power_plant="cl.site.s").rows() == []


def test_a_null_issue_ts_refuses_the_whole_write_on_a_double_axis() -> None:
    with pytest.raises(PointError) as refused:
        write_points(
            "FSOLARFC",
            [forecast(at(2, 0), RUN_1, 100.0), forecast(at(2, 0), None, 101.0)],  # type: ignore[arg-type]
        )

    assert refused.value.problems == ["row 2: issue_ts: a value is required"]
    assert query("FSOLARFC").all_issues().filter(power_plant="cl.site.s").rows() == []


def test_a_point_with_an_issue_ts_refuses_the_whole_write_on_a_single_axis() -> None:
    create_ticker(GENERATION)

    with pytest.raises(PointError) as refused:
        write_points(
            "FSOLAR",
            [
                {"power_plant": "cl.site.s", "ref_ts": at(1, 12), "value": 50.0},
                {"power_plant": "cl.site.s", "ref_ts": at(1, 13), "value": 51.0}
                | {"issue_ts": RUN_1, "source": "cen"},
            ],
        )

    assert refused.value.problems == [
        "row 2: the column source is unknown: FSOLAR's columns are power_plant, ref_ts and value",
        "row 2: the column issue_ts is unknown: FSOLAR is a single-axis ticker, so its points"
        " have no issue_ts",
    ]
    assert query("FSOLAR").filter(power_plant="cl.site.s").rows() == []


@pytest.mark.parametrize(
    "issue_mode",
    [
        lambda built: built.known_at(RUN_1),
        lambda built: built.known_at(),
        lambda built: built.issued_at(RUN_1),
        lambda built: built.all_issues(),
    ],
    ids=["known_at", "known_at_now", "at", "all"],
)
def test_an_issue_mode_on_a_single_axis_ticker_is_refused(
    issue_mode: Callable[[QueryBuilder], QueryBuilder],
) -> None:
    create_ticker(GENERATION)
    built = issue_mode(query("FSOLAR").filter(power_plant="cl.site.s"))

    with pytest.raises(QueryError) as refused:
        built.rows()

    assert refused.value.problems == [
        "FSOLAR is a single-axis ticker, so a query of it takes no issue mode"
    ]


@pytest.mark.usefixtures("three_runs")
@pytest.mark.parametrize(
    ("issue_mode", "issue", "values"),
    [
        (lambda built: built, None, [100.0, 111.0, 121.0, 132.0, 142.0]),
        (
            lambda built: built.known_at("2026-01-02T12:00"),
            {"known_at": "2026-01-02T12:00"},
            [100.0, 111.0, 121.0, 131.0],
        ),
        (
            lambda built: built.issued_at(RUN_1).known_at(),
            "known_at",
            [100.0, 111.0, 121.0, 132.0, 142.0],
        ),
        (
            lambda built: built.issued_at(RUN_2),
            {"at": "2026-01-02T06:00:00-03:00"},
            [111.0, 121.0, 131.0],
        ),
        (
            lambda built: built.all_issues(),
            "all",
            [100.0, 110.0, 111.0, 120.0, 121.0, 131.0, 132.0, 142.0],
        ),
    ],
    ids=["default", "known_at", "known_at_now", "at", "all"],
)
def test_an_issue_mode_built_in_python_and_parsed_from_json_is_one_model_with_one_result(
    issue_mode: Callable[[QueryBuilder], QueryBuilder], issue: object, values: list[float]
) -> None:
    built = issue_mode(query("FSOLARFC").filter(power_plant="cl.site.s"))
    document: dict[str, object] = {"ticker": "FSOLARFC", "dimensions": {"power_plant": "cl.site.s"}}
    if issue is not None:
        document["issue"] = issue

    parsed = Query.model_validate_json(json.dumps(document))

    assert built.model == parsed
    assert Query.model_validate(parsed.model_dump(mode="json")) == parsed
    assert (
        Query.model_validate(built.model.model_dump(mode="json", exclude_defaults=True)) == parsed
    )
    assert read_points(parsed).rows() == built.rows()
    assert [row["value"] for row in built.rows()] == values


ISSUE_MODE_SHAPE = (
    'an issue mode is "known_at" or "all", or an object that names one of known_at or at'
)


@pytest.mark.parametrize(
    ("issue", "errors"),
    [
        ("latest", [(("issue",), ISSUE_MODE_SHAPE)]),
        (True, [(("issue",), ISSUE_MODE_SHAPE)]),
        ({}, [(("issue",), ISSUE_MODE_SHAPE)]),
        ({"known_at": "2026-01-02", "at": "2026-01-02"}, [(("issue",), ISSUE_MODE_SHAPE)]),
        (
            {"known_at": "yesterday"},
            [(("issue", "known_at", "known_at"), "'yesterday' is not a date or an ISO timestamp")],
        ),
        (
            {"known_at": None},
            [(("issue", "known_at", "known_at"), "Input should be a valid string")],
        ),
        ({"at": None}, [(("issue", "at", "at"), "Input should be a valid string")]),
        (
            {"at": "2026-01-02", "every": "day"},
            [(("issue", "at", "every"), "Extra inputs are not permitted")],
        ),
    ],
)
def test_an_issue_mode_of_the_wrong_shape_is_refused(
    issue: object, errors: list[tuple[tuple[str, ...], str]]
) -> None:
    with pytest.raises(ValidationError) as refused:
        Query.model_validate(
            {"ticker": "FSOLARFC", "dimensions": {"power_plant": "cl.site.s"}, "issue": issue}
        )

    assert [(error["loc"], error["msg"]) for error in refused.value.errors()] == errors


def test_the_builder_refuses_an_unreadable_issue_instant_where_it_is_given() -> None:
    with pytest.raises(ValidationError, match="'noon' is not a date or an ISO timestamp"):
        query("FSOLARFC").known_at("noon")
    with pytest.raises(ValidationError, match="'noon' is not a date or an ISO timestamp"):
        query("FSOLARFC").issued_at("noon")


@pytest.mark.usefixtures("three_runs")
def test_each_series_is_read_known_at_its_own_latest_issue() -> None:
    site_t = {"power_plant": "cl.site.t"}
    write_points(
        "FSOLARFC",
        [
            forecast(at(2, 0), RUN_1, 30.0) | site_t,
            forecast(at(3, 12), RUN_1, 33.0) | site_t,
        ],
    )

    rows = query("FSOLARFC").known_at(RUN_3).filter(power_plant=["cl.site.t", "cl.site.s"]).rows()

    assert [(row["power_plant"], row["ref_ts"], row["value"]) for row in rows] == [
        ("cl.site.s", at(2, 0), 100.0),
        ("cl.site.s", at(2, 12), 111.0),
        ("cl.site.s", at(3, 0), 121.0),
        ("cl.site.s", at(3, 12), 132.0),
        ("cl.site.s", at(4, 0), 142.0),
        ("cl.site.t", at(2, 0), 30.0),
        ("cl.site.t", at(3, 12), 33.0),
    ]


def test_a_forecast_written_from_a_frame_reads_back_every_issue_as_a_frame() -> None:
    write_points(
        "FSOLARFC",
        pd.DataFrame(
            {
                "power_plant": ["cl.site.s", "cl.site.s", "cl.site.s"],
                "ref_ts": [datetime(2026, 1, 2, 12), datetime(2026, 1, 2, 12), at(3, 0)],
                "issue_ts": [datetime(2026, 1, 1, 6), datetime(2026, 1, 2, 6), RUN_2],
                "value": [110.0, None, 121.0],
            }
        ),
    )

    pd.testing.assert_frame_equal(
        query("FSOLARFC").all_issues().filter(power_plant="cl.site.s").read().to_pandas(),
        pd.DataFrame(
            {
                "power_plant": ["cl.site.s", "cl.site.s", "cl.site.s"],
                "ref_ts": pd.Series(
                    [at(2, 12), at(2, 12), at(3, 0)], dtype="datetime64[us, America/Santiago]"
                ),
                "issue_ts": pd.Series(
                    [RUN_1, RUN_2, RUN_2], dtype="datetime64[us, America/Santiago]"
                ),
                "value": [110.0, float("nan"), 121.0],
            }
        ),
    )


@pytest.fixture
def two_plants_two_runs(forecasts: Registry) -> None:
    """Sites S and T's forecasts for January 2 at 00:00 and 12:00, issued in runs 1 and 2."""
    write_points(
        "FSOLARFC",
        [
            forecast(at(2, 0), RUN_1, 100.0),
            forecast(at(2, 12), RUN_1, 110.0),
            forecast(at(2, 12), RUN_2, 111.0),
            forecast(at(2, 0), RUN_1, 30.0) | {"power_plant": "cl.site.t"},
            forecast(at(2, 12), RUN_1, 40.0) | {"power_plant": "cl.site.t"},
            forecast(at(2, 12), RUN_2, 42.0) | {"power_plant": "cl.site.t"},
        ],
    )


@pytest.mark.usefixtures("two_plants_two_runs")
def test_every_issue_reduced_over_plants_is_summed_issue_by_issue() -> None:
    rows = query("FSOLARFC").all_issues().reduce("sum", "power_plant").rows()

    assert rows == [
        {"ref_ts": at(2, 0), "issue_ts": RUN_1, "value": 130.0},
        {"ref_ts": at(2, 12), "issue_ts": RUN_1, "value": 150.0},
        {"ref_ts": at(2, 12), "issue_ts": RUN_2, "value": 153.0},
    ]


@pytest.mark.usefixtures("two_plants_two_runs")
def test_the_forecast_known_at_an_instant_reduced_over_plants_sums_the_current_issues() -> None:
    assert query("FSOLARFC").known_at(RUN_2).reduce("sum", "power_plant").rows() == [
        {"ref_ts": at(2, 0), "value": 130.0},
        {"ref_ts": at(2, 12), "value": 153.0},
    ]


@pytest.mark.usefixtures("two_plants_two_runs")
def test_every_issue_pivoted_by_plant_reads_a_row_per_ref_ts_and_issue_ts() -> None:
    result = query("FSOLARFC").all_issues().pivot("power_plant").read()

    assert result.rows() == [
        {"ref_ts": at(2, 0), "issue_ts": RUN_1, "cl.site.s": 100.0, "cl.site.t": 30.0},
        {"ref_ts": at(2, 12), "issue_ts": RUN_1, "cl.site.s": 110.0, "cl.site.t": 40.0},
        {"ref_ts": at(2, 12), "issue_ts": RUN_2, "cl.site.s": 111.0, "cl.site.t": 42.0},
    ]
    assert result.columns == {
        "cl.site.s": {"power_plant": "cl.site.s"},
        "cl.site.t": {"power_plant": "cl.site.t"},
    }


@pytest.mark.usefixtures("two_plants_two_runs")
def test_the_forecast_known_at_an_instant_keeps_each_plant_as_its_own_rows() -> None:
    rows = query("FSOLARFC").known_at(RUN_1).keep("power_plant").rows()

    assert [(row["power_plant"], row["ref_ts"], row["value"]) for row in rows] == [
        ("cl.site.s", at(2, 0), 100.0),
        ("cl.site.s", at(2, 12), 110.0),
        ("cl.site.t", at(2, 0), 30.0),
        ("cl.site.t", at(2, 12), 40.0),
    ]
