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
    series_of,
    write_points,
)
from tests.test_points import at, plants, point
from tests.testproject.models import Site, SolarPark

__all__ = ["plants"]  # The fixture, imported for pytest to find here.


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
    assert listed({}) == listed({"fuel": "diesel"}) + listed({"fuel": "solar"})


def test_series_are_listed_a_page_at_a_time_after_an_id(generation: dict[str, int]) -> None:
    every = series_of("FPOWERGEN")

    first = series_of("FPOWERGEN", limit=3)
    second = series_of("FPOWERGEN", after=first[-1].id, limit=3)
    diesel = series_of("FPOWERGEN", {"fuel": "diesel"}, after=every[0].id, limit=1)

    assert first == every[:3]
    assert second == every[3:]
    assert diesel == [every[1]]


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
