"""Series: an analyst lists a ticker's series, each with its id and its value of each dimension,
filtered by dimension values, and reads one series' points by its id.

The story is the generation ticker of `test_points`: hourly power generation by plant (sites of
the test project), fuel and scenario, in America/Santiago; and the solar forecast of
`test_double_axis`, run every morning at 06:00, for its issue modes.
"""

from __future__ import annotations

import pytest

from combupy.registry import Registry
from combupy.timeseries import (
    Series,
    SeriesError,
    query,
    query_series,
    series_of,
    write_points,
)
from tests.test_double_axis import RUN_1, RUN_2, forecast, forecasts, three_runs
from tests.test_points import at, plants, point
from tests.testproject.models import Site, SolarPark

__all__ = ["forecasts", "plants", "three_runs"]  # The fixtures, imported for pytest to find here.


@pytest.fixture
def generation(plants: Registry) -> dict[str, int]:
    """Four series of the generation ticker, each written in a write of its own, so that their
    ids come in this order: the entity ids of sites S and T and solar park P, by key."""
    for plant, fuel, scenario in [
        ("cl.site.s", "diesel", "avg"),
        ("cl.site.t", "diesel", "avg"),
        ("cl.site.s", "diesel", "p90"),
        ("cl.solar_park.p", "solar", "avg"),
    ]:
        write_points("FPOWERGEN", [point(plant, fuel, at(1, 0), 1.0, scenario)])
    return {
        "s": Site.objects.get(key="cl.site.s").id,
        "t": Site.objects.get(key="cl.site.t").id,
        "p": SolarPark.objects.get(key="cl.solar_park.p").id,
    }


def test_a_ticker_s_series_are_listed_in_id_order_with_each_dimension_s_value(
    generation: dict[str, int],
) -> None:
    s, t, p = generation["s"], generation["t"], generation["p"]

    listed = series_of("FPOWERGEN")

    assert [series.dimensions for series in listed] == [
        {"power_plant": s, "fuel": "diesel", "scenario": "avg"},
        {"power_plant": t, "fuel": "diesel", "scenario": "avg"},
        {"power_plant": s, "fuel": "diesel", "scenario": "p90"},
        {"power_plant": p, "fuel": "solar", "scenario": "avg"},
    ]
    assert [series.ticker for series in listed] == ["FPOWERGEN"] * 4
    ids = [series.id for series in listed]
    assert ids == sorted(ids)
    assert len(set(ids)) == 4
    assert all(isinstance(series, Series) for series in listed)


def test_series_are_filtered_by_the_values_of_the_dimensions_given(
    generation: dict[str, int],
) -> None:
    s, t = generation["s"], generation["t"]
    site_s = Site.objects.get(key="cl.site.s")

    def listed(values: dict[str, object]) -> list[dict[str, int | str]]:
        return [dict(series.dimensions) for series in series_of("FPOWERGEN", values)]

    assert listed({"fuel": "diesel", "scenario": "avg"}) == [
        {"power_plant": s, "fuel": "diesel", "scenario": "avg"},
        {"power_plant": t, "fuel": "diesel", "scenario": "avg"},
    ]
    by_site_s = [
        {"power_plant": s, "fuel": "diesel", "scenario": "avg"},
        {"power_plant": s, "fuel": "diesel", "scenario": "p90"},
    ]
    assert listed({"power_plant": s}) == by_site_s
    assert listed({"power_plant": "cl.site.s"}) == by_site_s
    assert listed({"power_plant": site_s}) == by_site_s
    assert listed({"power_plant": "cl.site.s", "fuel": "diesel", "scenario": "p90"}) == [
        {"power_plant": s, "fuel": "diesel", "scenario": "p90"}
    ]
    assert listed({"fuel": "coal"}) == []
    assert listed({"power_plant": "cl.site.atlantis"}) == []
    assert listed({"power_plant": 10**30}) == []  # An id beyond those the database holds.
    assert listed({}) == listed({"fuel": "diesel"}) + listed({"fuel": "solar"})


def test_series_are_listed_a_page_at_a_time_after_an_id(generation: dict[str, int]) -> None:
    every = series_of("FPOWERGEN")

    first = series_of("FPOWERGEN", limit=3)
    second = series_of("FPOWERGEN", after=first[-1].id, limit=3)
    diesel = series_of("FPOWERGEN", {"fuel": "diesel"}, after=every[0].id, limit=1)

    assert first == every[:3]
    assert second == every[3:]
    assert diesel == [every[1]]
    assert series_of("FPOWERGEN", after=10**30) == []  # After any id the database holds.
    assert series_of("FPOWERGEN", after=-(10**30)) == every


def test_listing_the_series_of_an_unknown_ticker_is_refused(generation: dict[str, int]) -> None:
    with pytest.raises(LookupError, match=r"^there is no ticker FNOTHING$"):
        series_of("FNOTHING")


def test_a_filter_naming_unknown_dimensions_or_giving_values_a_dimension_can_t_hold_is_refused(
    generation: dict[str, int],
) -> None:
    with pytest.raises(SeriesError) as error:
        series_of("FPOWERGEN", {"colour": "red", "fuel": 1, "power_plant": 2.5, "size": "xl"})

    assert error.value.ticker == "FPOWERGEN"
    assert error.value.problems == [
        "FPOWERGEN has no dimensions colour and size",
        "power_plant: an entity is given as an entity, an id or a key, not 2.5",
        "fuel: the value must be text, not 1",
    ]
    assert error.value.dimensions == {  # Each dimension's problem, as a caller names it.
        "colour": "FPOWERGEN has no dimension colour",
        "fuel": "the value must be text, not 1",
        "power_plant": "an entity is given as an entity, an id or a key, not 2.5",
        "size": "FPOWERGEN has no dimension size",
    }


def test_one_series_points_are_read_by_its_id_over_a_range(generation: dict[str, int]) -> None:
    write_points(
        "FPOWERGEN",
        [
            point(plant, "diesel", at(1, hour), float(10 * hour + offset), scenario)
            for plant, scenario, offset in [("cl.site.s", "p90", 1), ("cl.site.s", "avg", 2)]
            for hour in range(1, 4)
        ],
    )
    [p90] = series_of("FPOWERGEN", {"power_plant": "cl.site.s", "scenario": "p90"})

    rows = query_series(p90.id).range(at(1, 1), at(1, 3)).rows()

    assert rows == [
        point("cl.site.s", "diesel", at(1, 1), 11.0, "p90"),
        point("cl.site.s", "diesel", at(1, 2), 21.0, "p90"),
    ]
    assert query_series(p90.id).range(at(1, 3), at(1, 3), until_inclusive=True).rows() == [
        point("cl.site.s", "diesel", at(1, 3), 31.0, "p90")
    ]


def test_a_series_query_is_a_query_filtering_each_dimension_to_the_series_value(
    generation: dict[str, int],
) -> None:
    [series] = series_of("FPOWERGEN", {"power_plant": "cl.site.t"})

    built = query_series(series.id, time_zone="UTC")

    assert built.model == (
        query("FPOWERGEN", time_zone="UTC")
        .filter(power_plant=generation["t"], fuel="diesel", scenario="avg")
        .model
    )


@pytest.fixture
def site_t_forecast(three_runs: None) -> None:
    """Site T's forecast too, beside site S's three runs."""
    write_points(
        "FSOLARFC",
        [{"power_plant": "cl.site.t", "ref_ts": at(2, 12), "issue_ts": RUN_1, "value": 7.0}],
    )


@pytest.mark.usefixtures("site_t_forecast")
def test_one_series_of_a_double_axis_ticker_is_read_in_each_issue_mode() -> None:
    [site_s] = series_of("FSOLARFC", {"power_plant": "cl.site.s"})

    def values(rows: list[dict[str, object]]) -> list[tuple[object, ...]]:
        return [tuple(row.values()) for row in rows]

    assert values(query_series(site_s.id).rows()) == [
        ("cl.site.s", at(2, 0), 100.0),
        ("cl.site.s", at(2, 12), 111.0),
        ("cl.site.s", at(3, 0), 121.0),
        ("cl.site.s", at(3, 12), 132.0),
        ("cl.site.s", at(4, 0), 142.0),
    ]
    assert query_series(site_s.id).known_at().rows() == query_series(site_s.id).rows()
    assert values(query_series(site_s.id).known_at(at(2, 12)).rows()) == [
        ("cl.site.s", at(2, 0), 100.0),
        ("cl.site.s", at(2, 12), 111.0),
        ("cl.site.s", at(3, 0), 121.0),
        ("cl.site.s", at(3, 12), 131.0),
    ]
    assert values(query_series(site_s.id).issued_at(RUN_2).rows()) == [
        ("cl.site.s", at(2, 12), 111.0),
        ("cl.site.s", at(3, 0), 121.0),
        ("cl.site.s", at(3, 12), 131.0),
    ]
    every_issue = query_series(site_s.id).range(at(2, 0), at(3, 0)).all_issues().rows()
    assert every_issue == [
        forecast(at(2, 0), RUN_1, 100.0),
        forecast(at(2, 12), RUN_1, 110.0),
        forecast(at(2, 12), RUN_2, 111.0),
    ]


def test_querying_a_series_that_doesn_t_exist_is_refused(generation: dict[str, int]) -> None:
    last = series_of("FPOWERGEN")[-1]

    with pytest.raises(LookupError, match=r"^there is no series 99999$"):
        query_series(99999)
    with pytest.raises(LookupError, match=rf"^there is no series {last.id + 1}$"):
        query_series(last.id + 1)
    with pytest.raises(LookupError, match=r"^there is no series 1(0){30}$"):
        query_series(10**30)  # Beyond the ids the database holds.
