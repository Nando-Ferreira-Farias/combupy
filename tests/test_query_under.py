"""Under: an analyst selects the plants under an entity of a hierarchy, at an as-of instant, and
applies a dimension's operation to them only.

The story is the test project's geography (`tests/testproject/data`): sites S and T sit in the
commune of Chillán, which moved from Biobío to the new region of Ñuble when Ñuble split out on
2018-09-06; site T exists from 2018-01-01. Their hourly generation is read at 00:00 and 01:00 on
January 1, 2026, in Santiago.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

import combupy
from combupy.data_contract import read_folder
from combupy.registry import Registry
from combupy.sync import sync
from combupy.timeseries import (
    EntityDimension,
    Query,
    QueryBuilder,
    QueryError,
    QueryResult,
    Ticker,
    create_ticker,
    query,
    read_points,
    write_points,
)
from tests.test_points import GENERATION, at, point, statements_of
from tests.testproject.models import GeoAdmin, Machine, Region, Site, SiteComposition

DATA = Path(__file__).parent / "testproject" / "data"


@pytest.fixture
def regions(timeseries: str, registry: Registry, monkeypatch: pytest.MonkeyPatch) -> Registry:
    """The test project's data, the generation ticker, and the diesel generation of sites S
    and T, with plain dates read in America/Santiago."""
    monkeypatch.setenv("COMBUPY_TIME_ZONE", "America/Santiago")
    registry = combupy.setup()
    for dataset in ("cl.curated", "test.sample", "test.other"):
        sync(read_folder(DATA / dataset).desired_state())
    create_ticker(GENERATION)
    write_points(
        "FPOWERGEN",
        [
            point("cl.site.s", "diesel", at(1, 0), 1.0),
            point("cl.site.s", "diesel", at(1, 1), 2.0),
            point("cl.site.t", "diesel", at(1, 0), 10.0),
            point("cl.site.t", "diesel", at(1, 1), 20.0),
        ],
    )
    return registry


pytestmark = pytest.mark.usefixtures("regions")


def summed(at_0h: float, at_1h: float) -> list[dict[str, Any]]:
    """The rows of the plants' diesel generation summed: at 00:00, then at 01:00."""
    return [
        {"fuel": "diesel", "scenario": "avg", "ref_ts": at(1, 0), "value": at_0h},
        {"fuel": "diesel", "scenario": "avg", "ref_ts": at(1, 1), "value": at_1h},
    ]


def test_summing_the_plants_under_a_region_totals_those_under_it_at_the_as_of_instant() -> None:
    def under(region: str, as_of: str) -> list[dict[str, Any]]:
        return (
            query("FPOWERGEN")
            .filter(fuel="diesel", scenario="avg")
            .reduce("sum", "power_plant")
            .under("power_plant", region, GeoAdmin, as_of=as_of)
            .rows()
        )

    assert under("cl.region.biobio", "2017-06-01") == summed(1.0, 2.0)  # Before site T.
    assert under("cl.region.biobio", "2018-06-01") == summed(11.0, 22.0)
    assert under("cl.region.nuble", "2018-06-01") == []
    assert under("cl.region.nuble", "2019-01-01") == summed(11.0, 22.0)
    assert under("cl.region.biobio", "2019-01-01") == []


def of_site(key: str) -> list[dict[str, Any]]:
    """The rows of a site's diesel generation."""
    values = {"cl.site.s": (1.0, 2.0), "cl.site.t": (10.0, 20.0)}[key]
    return [point(key, "diesel", at(1, hour), value) for hour, value in enumerate(values)]


def test_filtering_or_keeping_the_plants_under_a_region_reads_only_those_under_it() -> None:
    diesel = query("FPOWERGEN").filter(fuel="diesel", scenario="avg")

    def under_biobio(builder: QueryBuilder, as_of: str) -> list[dict[str, Any]]:
        return builder.under("power_plant", "cl.region.biobio", GeoAdmin, as_of=as_of).rows()

    assert under_biobio(diesel.keep("power_plant"), "2017-06-01") == of_site("cl.site.s")
    assert under_biobio(diesel.keep("power_plant"), "2018-06-01") == [
        *of_site("cl.site.s"),
        *of_site("cl.site.t"),
    ]
    assert under_biobio(diesel.keep("power_plant", exclude="cl.site.s"), "2018-06-01") == (
        of_site("cl.site.t")
    )
    assert under_biobio(diesel.filter(power_plant=["cl.site.s", "cl.site.t"]), "2017-06-01") == (
        of_site("cl.site.s")
    )


def test_pivoting_the_plants_under_a_region_makes_a_column_of_each_plant_under_it() -> None:
    def pivoted_under_biobio(as_of: str) -> QueryResult:
        return (
            query("FPOWERGEN")
            .filter(fuel="diesel", scenario="avg")
            .pivot("power_plant")
            .under("power_plant", "cl.region.biobio", GeoAdmin, as_of=as_of)
            .read()
        )

    before_site_t = pivoted_under_biobio("2017-06-01")
    with_site_t = pivoted_under_biobio("2018-06-01")

    assert before_site_t.names == ("fuel", "scenario", "ref_ts", "cl.site.s")
    assert before_site_t.records == [
        ("diesel", "avg", at(1, 0), 1.0),
        ("diesel", "avg", at(1, 1), 2.0),
    ]
    assert with_site_t.names == ("fuel", "scenario", "ref_ts", "cl.site.s", "cl.site.t")
    assert with_site_t.records == [
        ("diesel", "avg", at(1, 0), 1.0, 10.0),
        ("diesel", "avg", at(1, 1), 2.0, 20.0),
    ]


def test_selecting_entities_under_an_entity_on_a_value_dimension_is_refused() -> None:
    built = (
        query("FPOWERGEN")
        .keep("power_plant", "fuel")
        .filter(scenario="avg")
        .under("fuel", "cl.region.nuble", GeoAdmin)
        .under("scenario", "cl.commune.chillan", "geo_admin")
    )

    with pytest.raises(QueryError) as refused:
        built.rows()

    assert refused.value.problems == [
        "the dimension fuel holds text, so it can't select the entities under cl.region.nuble",
        "the dimension scenario holds text, so it can't select the entities under"
        " cl.commune.chillan",
    ]


def test_selecting_entities_under_an_unknown_entity_is_refused() -> None:
    by_fuel = query("FPOWERGEN").reduce("sum", "power_plant").keep("fuel", "scenario")

    with pytest.raises(QueryError) as refused:
        by_fuel.under("power_plant", "cl.region.atlantis", GeoAdmin).rows()
    with pytest.raises(QueryError) as refused_too:
        by_fuel.under("power_plant", -1, GeoAdmin).rows()

    assert refused.value.problems == [
        "the dimension power_plant can't select the entities under cl.region.atlantis, since"
        " there is no such entity",
    ]
    assert refused_too.value.problems == [
        "the dimension power_plant can't select the entities under -1, since there is no such"
        " entity",
    ]


def test_an_unknown_hierarchy_is_refused_with_the_querys_other_problems_before_it_runs() -> None:
    """The catalog knows the hierarchies, so the query doesn't run, and an unknown entity it
    names as well goes unreported."""
    wrong = (
        query("FPOWERGEN")
        .reduce("sum", "power_plant")
        .under("power_plant", "cl.region.atlantis", "geo_admn")
        .keep("fuel")
        .issued_at("2026-01-01")
    )

    with pytest.raises(QueryError) as refused:
        wrong.rows()

    assert refused.value.problems == [
        "every dimension needs an operation, and the dimension scenario has none",
        "the dimension power_plant can't select the entities in the hierarchy geo_admn, since"
        " there is no such hierarchy",
        "FPOWERGEN is a single-axis ticker, so a query of it takes no issue mode",
    ]


def test_under_built_in_python_and_parsed_from_json_is_one_model_with_one_result() -> None:
    nuble = Region.objects.get(key="cl.region.nuble")
    built = (
        query("FPOWERGEN")
        .filter(fuel="diesel", scenario="avg")
        .reduce("sum", "power_plant")
        .under("power_plant", nuble, GeoAdmin, as_of=date(2019, 1, 1))
    )
    parsed = Query.model_validate_json(
        json.dumps(
            {
                "ticker": "FPOWERGEN",
                "dimensions": {
                    "power_plant": {
                        "reduce": "sum",
                        "under": {
                            "entity": nuble.id,
                            "hierarchy": "geo_admin",
                            "as_of": "2019-01-01",
                        },
                    },
                    "fuel": "diesel",
                    "scenario": "avg",
                },
            }
        )
    )

    assert built.model == parsed
    assert Query.model_validate(parsed.model_dump(mode="json")) == parsed
    assert read_points(parsed) == built.read()
    assert built.rows() == summed(11.0, 22.0)


def test_a_query_that_selects_entities_under_one_reads_in_one_sql_statement(
    regions: Registry,
) -> None:
    filtered = query("FPOWERGEN").filter(power_plant="cl.site.s", fuel="diesel", scenario="avg")
    under_a_region = (
        query("FPOWERGEN")
        .filter(fuel="diesel", scenario="avg")
        .reduce("sum", "power_plant")
        .under("power_plant", "cl.region.nuble", GeoAdmin)
    )

    assert statements_of(regions, under_a_region.rows) == statements_of(regions, filtered.rows)


def test_two_entity_dimensions_may_each_select_the_entities_under_one() -> None:
    create_ticker(
        Ticker(
            "FSUPPLY",
            "Supply from machines to sites",
            value_type="float",
            time_axis_mode="single",
            data_table="supply",
            dimensions=[EntityDimension("machine", Machine), EntityDimension("site", Site)],
        )
    )
    write_points(
        "FSUPPLY",
        [
            {"machine": machine, "site": site, "ref_ts": at(1, 0), "value": value}
            for machine, site, value in [
                ("cl.machine.m1", "cl.site.s", 1.0),
                ("cl.machine.m1", "cl.site.t", 2.0),
                ("cl.machine.m2", "cl.site.s", 4.0),
            ]
        ],
    )

    rows = (
        query("FSUPPLY")
        .keep("machine")
        .reduce("sum", "site")
        .under("machine", "cl.site.s", SiteComposition)
        .under("site", "cl.commune.chillan", GeoAdmin, as_of="2017-06-01")
        .rows()
    )

    # Machine m2 sits in no site, and site T was not in Chillán yet.
    assert rows == [{"machine": "cl.machine.m1", "ref_ts": at(1, 0), "value": 1.0}]


def test_the_entity_that_entities_are_selected_under_is_not_one_of_them() -> None:
    # Site S sits at the top of the site composition, with its machine m1 under it.
    rows = (
        query("FPOWERGEN")
        .filter(fuel="diesel", scenario="avg")
        .keep("power_plant")
        .under("power_plant", "cl.site.s", SiteComposition)
        .rows()
    )

    assert rows == []


def test_the_entities_under_one_follow_each_childs_edge_from_the_dataset_that_ranks_first() -> None:
    def under(commune: str) -> list[dict[str, Any]]:
        return (
            query("FPOWERGEN")
            .filter(fuel="diesel", scenario="avg")
            .keep("power_plant")
            .under("power_plant", commune, GeoAdmin, as_of="2019-01-01")
            .rows()
        )

    # test.other places site S in Pinto from the split, but test.sample ranks first.
    assert under("cl.commune.chillan") == [*of_site("cl.site.s"), *of_site("cl.site.t")]
    assert under("cl.commune.pinto") == []


def test_the_tree_is_read_now_by_default_and_a_plain_as_of_date_in_the_querys_time_zone() -> None:
    def under_nuble(as_of: str | None, time_zone: str | None = None) -> list[dict[str, Any]]:
        return (
            query("FPOWERGEN", time_zone=time_zone)
            .filter(fuel="diesel", scenario="avg")
            .reduce("sum", "power_plant")
            .under("power_plant", "cl.region.nuble", GeoAdmin, as_of=as_of)
            .rows()
        )

    assert under_nuble(None) == summed(11.0, 22.0)
    # Ñuble split out at local midnight in Santiago, 03:00 UTC.
    assert under_nuble("2018-09-06") == summed(11.0, 22.0)
    assert under_nuble("2018-09-06", time_zone="UTC") == []


def test_a_dimensions_selector_stays_when_its_operation_changes_and_needs_one_first() -> None:
    kept = (
        query("FPOWERGEN")
        .filter(fuel="diesel", scenario="avg")
        .keep("power_plant")
        .under("power_plant", "cl.region.biobio", GeoAdmin, as_of="2017-06-01")
    )

    assert kept.reduce("sum", "power_plant").rows() == summed(1.0, 2.0)
    assert kept.filter(power_plant=["cl.site.s", "cl.site.t"]).rows() == of_site("cl.site.s")
    with pytest.raises(
        ValueError, match="the dimension power_plant has no operation yet: state it"
    ):
        query("FPOWERGEN").under("power_plant", "cl.region.biobio", GeoAdmin)


def test_under_selectors_of_the_wrong_shape_are_refused_with_every_mistake() -> None:
    nuble = "cl.region.nuble"
    with pytest.raises(ValidationError) as refused:
        Query.model_validate(
            {
                "ticker": "FPOWERGEN",
                "dimensions": {
                    "a": {"keep": {}, "under": {"entity": nuble}},
                    "b": {"reduce": "sum", "under": {"entity": True, "hierarchy": "geo_admin"}},
                    "c": {
                        "pivot": {},
                        "under": {"entity": nuble, "hierarchy": "g", "as_of": "soon"},
                    },
                    "d": {"filter": "x", "under": {"entity": 1, "hierarchy": "", "depth": 2}},
                    "e": {"under": {"entity": nuble, "hierarchy": "geo_admin"}},
                },
            }
        )

    assert [(error["loc"], error["msg"]) for error in refused.value.errors()] == [
        (("dimensions", "a", "under", "hierarchy"), "Field required"),
        (
            ("dimensions", "b", "under", "entity"),
            "a dimension's value is text, or an entity's id or key, not True",
        ),
        (
            ("dimensions", "c", "under", "as_of"),
            "'soon' is not a date or an ISO timestamp",
        ),
        (
            ("dimensions", "d", "under", "hierarchy"),
            "String should have at least 1 character",
        ),
        (("dimensions", "d", "under", "depth"), "Extra inputs are not permitted"),
        (
            ("dimensions", "e"),
            "an operation's object names exactly one of filter, keep, reduce or pivot",
        ),
    ]
