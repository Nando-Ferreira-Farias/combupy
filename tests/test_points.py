"""Points: a data engineer writes a ticker's points from rows, and an analyst reads them back with
queries that state an operation for every dimension.

The story is hourly power generation by plant (sites of the test project), fuel and scenario, in
America/Santiago, where local midnight is 03:00Z in January.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa
from pydantic import ValidationError

import combupy
from combupy.registry import Registry
from combupy.sync import Claim, Dataset, DesiredState, sync
from combupy.timeseries import (
    EntityDimension,
    Filter,
    PointError,
    Query,
    QueryBuilder,
    QueryError,
    Ticker,
    ValueDimension,
    ValueType,
    create_ticker,
    get_ticker,
    query,
    read_points,
    series_of,
    update_ticker,
    write_points,
)
from combupy.timeseries.points import PointWriter
from combupy.timeseries.query_model import dimension_problems
from combupy.timeseries.store import TickerStore
from tests.test_tickers import in_another_session
from tests.testproject.models import Machine, Site, SolarPark

SANTIAGO = ZoneInfo("America/Santiago")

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
    unit="MWh",
)

SAMPLE = Dataset("test.sample", kind="curated")


@pytest.fixture
def plants(timeseries: str, registry: Registry, monkeypatch: pytest.MonkeyPatch) -> Registry:
    """The generation ticker, with sites S, T (from 2018) and solar park P, and machine m1
    claimed, and plain dates read in America/Santiago."""
    monkeypatch.setenv("COMBUPY_TIME_ZONE", "America/Santiago")
    registry = combupy.setup()
    sync(
        DesiredState(
            SAMPLE,
            claims=[
                Claim("cl.site.s", Site, "Site S"),
                Claim("cl.site.t", Site, "Site T", start="2018-01-01"),
                Claim("cl.solar_park.p", SolarPark, "Solar park P"),
                Claim("cl.machine.m1", Machine, "Site S machine 1"),
            ],
        )
    )
    create_ticker(GENERATION)
    return registry


pytestmark = pytest.mark.usefixtures("plants")


def at(day: int, hour: int) -> datetime:
    """An hour of January 2026 in Santiago."""
    return datetime(2026, 1, day, hour, tzinfo=SANTIAGO)


def point(
    plant: object, fuel: object, ref_ts: object, value: object, scenario: str = "avg"
) -> dict[str, object]:
    """A row of the generation ticker, as a loader writes it."""
    return {
        "power_plant": plant,
        "fuel": fuel,
        "scenario": scenario,
        "ref_ts": ref_ts,
        "value": value,
    }


def test_points_written_from_rows_read_back_through_a_filter_query() -> None:
    write_points(
        "FPOWERGEN",
        [
            point("cl.site.s", "diesel", at(1, 0), 10.0),
            point("cl.site.s", "diesel", at(1, 1), 12.5),
            point("cl.site.s", "coal", at(1, 0), 80.0),
            point("cl.site.t", "diesel", at(1, 0), 3.0),
            point("cl.site.s", "diesel", at(1, 0), 9.0, scenario="p90"),
        ],
    )

    rows = query("FPOWERGEN").filter(power_plant="cl.site.s", fuel="diesel", scenario="avg").rows()

    assert rows == [
        point("cl.site.s", "diesel", at(1, 0), 10.0),
        point("cl.site.s", "diesel", at(1, 1), 12.5),
    ]


def test_an_entity_given_as_an_entity_an_id_or_a_key_names_one_series(
    plants: Registry,
) -> None:
    site_s = Site.objects.get(key="cl.site.s")
    write_points(
        "FPOWERGEN",
        [
            point("cl.site.s", "diesel", at(1, 0), 1.0),
            point(site_s.id, "diesel", at(1, 1), 2.0),
            point(site_s, "diesel", at(1, 2), 3.0),
        ],
    )
    write_points("FPOWERGEN", [point(site_s, "diesel", at(1, 1), 4.0)])

    for plant in ("cl.site.s", site_s.id, site_s):
        assert query("FPOWERGEN").filter(
            power_plant=plant, fuel="diesel", scenario="avg"
        ).rows() == [
            point("cl.site.s", "diesel", at(1, 0), 1.0),
            point("cl.site.s", "diesel", at(1, 1), 4.0),
            point("cl.site.s", "diesel", at(1, 2), 3.0),
        ]
    assert [series.dimensions for series in series_of("FPOWERGEN")] == [
        {"power_plant": site_s.id, "fuel": "diesel", "scenario": "avg"}
    ]


def test_points_are_written_whatever_the_lifetime_of_their_entities() -> None:
    before_site_t = datetime(2010, 1, 1, tzinfo=SANTIAGO)

    write_points("FPOWERGEN", [point("cl.site.t", "diesel", before_site_t, 1.0)])

    assert query("FPOWERGEN").filter(
        power_plant="cl.site.t", fuel="diesel", scenario="avg"
    ).rows() == [point("cl.site.t", "diesel", before_site_t, 1.0)]


def test_a_plant_of_a_subtype_of_the_dimensions_entity_type_is_accepted() -> None:
    write_points("FPOWERGEN", [point("cl.solar_park.p", "solar", at(1, 12), 50.0)])

    assert query("FPOWERGEN").filter(
        power_plant="cl.solar_park.p", fuel="solar", scenario="avg"
    ).rows() == [point("cl.solar_park.p", "solar", at(1, 12), 50.0)]


@pytest.mark.parametrize(
    ("plant", "problem"),
    [
        ("cl.site.x", "power_plant: there is no entity cl.site.x"),
        (10**9, "power_plant: there is no entity with the id 1000000000"),
        ("cl.machine.m1", "power_plant: cl.machine.m1 is a machine, not a site"),
    ],
)
def test_a_plant_that_is_no_site_refuses_the_whole_write(
    plants: Registry, plant: object, problem: str
) -> None:
    with pytest.raises(PointError) as refused:
        write_points(
            "FPOWERGEN",
            [point("cl.site.s", "diesel", at(1, 0), 1.0), point(plant, "diesel", at(1, 1), 2.0)],
        )

    assert refused.value.problems == [problem]
    assert str(refused.value) == f"the points of FPOWERGEN are refused:\n  {problem}"
    assert series_of("FPOWERGEN") == []


def test_every_plant_that_is_no_site_is_listed() -> None:
    machine = Machine.objects.get(key="cl.machine.m1")

    with pytest.raises(PointError) as refused:
        write_points(
            "FPOWERGEN",
            [
                point("cl.site.y", "diesel", at(1, 0), 1.0),
                point(machine.id, "diesel", at(1, 0), 1.0),
                point("cl.site.x", "coal", at(1, 0), 1.0),
                point("cl.site.x", "diesel", at(1, 0), 1.0),
            ],
        )

    assert refused.value.problems == [
        "power_plant: cl.machine.m1 is a machine, not a site",
        "power_plant: there is no entity cl.site.x",
        "power_plant: there is no entity cl.site.y",
    ]


def test_an_entity_is_checked_when_its_series_is_registered_not_when_it_is_written_again() -> None:
    """Solar park P becomes a site: its series of a ticker of solar parks stays writable, while a
    new series of a site is refused."""
    create_ticker(
        Ticker(
            "FSOLAR",
            "Solar generation",
            "float",
            "single",
            "solar",
            [EntityDimension("park", SolarPark)],
        )
    )
    write_points("FSOLAR", [{"park": "cl.solar_park.p", "ref_ts": at(1, 0), "value": 1.0}])
    sync(
        DesiredState(
            SAMPLE,
            claims=[
                Claim("cl.site.s", Site, "Site S"),
                Claim("cl.site.t", Site, "Site T", start="2018-01-01"),
                Claim("cl.solar_park.p", Site, "Solar park P, now a site"),
                Claim("cl.machine.m1", Machine, "Site S machine 1"),
            ],
        )
    )

    write_points("FSOLAR", [{"park": "cl.solar_park.p", "ref_ts": at(1, 1), "value": 2.0}])
    with pytest.raises(PointError) as refused:
        write_points(
            "FSOLAR",
            [
                {"park": "cl.solar_park.p", "ref_ts": at(1, 2), "value": 3.0},
                {"park": "cl.site.s", "ref_ts": at(1, 2), "value": 3.0},
            ],
        )

    assert refused.value.problems == ["park: cl.site.s is a site, not a solar_park"]
    assert query("FSOLAR").filter(park="cl.solar_park.p").rows() == [
        {"park": "cl.solar_park.p", "ref_ts": at(1, 0), "value": 1.0},
        {"park": "cl.solar_park.p", "ref_ts": at(1, 1), "value": 2.0},
    ]


def diesel_of_site_s() -> list[dict[str, object]]:
    """Site S's diesel generation in the average scenario, read back."""
    return query("FPOWERGEN").filter(power_plant="cl.site.s", fuel="diesel", scenario="avg").rows()


def test_rewriting_a_point_replaces_its_value_and_a_null_value_reads_back_as_null() -> None:
    write_points(
        "FPOWERGEN",
        [
            point("cl.site.s", "diesel", at(1, 0), 10.0),
            point("cl.site.s", "diesel", at(1, 1), 11.0),
            point("cl.site.s", "diesel", at(1, 2), 12.0),
        ],
    )

    write_points(
        "FPOWERGEN",
        [
            point("cl.site.s", "diesel", at(1, 1), 21.0),
            point("cl.site.s", "diesel", at(1, 2), None),
            point("cl.site.s", "diesel", at(1, 3), None),
        ],
    )

    assert diesel_of_site_s() == [
        point("cl.site.s", "diesel", at(1, 0), 10.0),
        point("cl.site.s", "diesel", at(1, 1), 21.0),
        point("cl.site.s", "diesel", at(1, 2), None),
        point("cl.site.s", "diesel", at(1, 3), None),
    ]


def test_a_point_written_twice_in_one_call_takes_the_last_rows_value() -> None:
    write_points(
        "FPOWERGEN",
        [
            point("cl.site.s", "diesel", at(1, 0), 10.0),
            point("cl.site.s", "diesel", at(1, 0), None),
            point("cl.site.s", "diesel", at(1, 0), 30.0),
            point("cl.site.s", "diesel", at(1, 1), 11.0),
            point("cl.site.s", "diesel", at(1, 1), None),
        ],
    )

    assert diesel_of_site_s() == [
        point("cl.site.s", "diesel", at(1, 0), 30.0),
        point("cl.site.s", "diesel", at(1, 1), None),
    ]


def without(row: dict[str, object], *columns: str) -> dict[str, object]:
    return {name: value for name, value in row.items() if name not in columns}


COLUMNS = "FPOWERGEN's columns are power_plant, fuel, scenario, ref_ts and value"


@pytest.mark.parametrize(
    ("wrong", "problems"),
    [
        (
            point("cl.site.t", "diesel", at(1, 0), "12.5"),
            ["row 3: value: FPOWERGEN holds float values, and '12.5' is not a number"],
        ),
        (
            point("cl.site.t", "diesel", at(1, 0), True),
            ["row 3: value: FPOWERGEN holds float values, and True is not a number"],
        ),
        (
            without(point("cl.site.t", "diesel", at(1, 0), 1.0), "fuel"),
            ["row 3: the column fuel is missing"],
        ),
        (
            point("cl.site.t", "diesel", at(1, 0), 1.0) | {"plant": "cl.site.t"},
            [f"row 3: the column plant is unknown: {COLUMNS}"],
        ),
        (
            without(point("cl.site.t", "diesel", at(1, 0), 1.0), "fuel", "scenario", "value")
            | {"source": "cen", "values": 1.0},
            [
                "row 3: the columns fuel, scenario and value are missing",
                f"row 3: the columns source and values are unknown: {COLUMNS}",
            ],
        ),
        (
            point(None, 3, "yesterday", 1.0, scenario=""),
            [
                "row 3: power_plant: a value is required",
                "row 3: fuel: the value must be text, not 3",
                "row 3: scenario: a value is required",
                "row 3: ref_ts: 'yesterday' is not a date or an ISO timestamp",
            ],
        ),
        (
            point(2.5, "diesel", None, 1.0),
            [
                "row 3: power_plant: an entity is given as an entity, an id or a key, not 2.5",
                "row 3: ref_ts: a value is required",
            ],
        ),
        (
            point("cl.site.t", "diesel", 1767236400, 1.0),
            ["row 3: ref_ts: an instant is a datetime, a date or an ISO string, not 1767236400"],
        ),
        (("cl.site.t", "diesel"), ["row 3: a row maps column names to values, not tuple"]),
    ],
)
def test_a_wrong_row_refuses_the_whole_write(
    plants: Registry, wrong: object, problems: list[str]
) -> None:
    write_points("FPOWERGEN", [point("cl.site.s", "diesel", at(1, 0), 10.0)])
    series = series_of("FPOWERGEN")

    with pytest.raises(PointError) as refused:
        write_points(
            "FPOWERGEN",
            [
                point("cl.site.s", "diesel", at(1, 0), 20.0),
                point("cl.site.t", "coal", at(1, 0), 5.0),
                wrong,  # type: ignore[list-item]
                point("cl.site.t", "diesel", at(1, 0), 1.0),
            ],
        )

    assert refused.value.problems == problems
    assert diesel_of_site_s() == [point("cl.site.s", "diesel", at(1, 0), 10.0)]
    assert series_of("FPOWERGEN") == series


@pytest.mark.parametrize(
    ("value_type", "written", "read"),
    [
        ("float", [1, 2.5, Decimal("0.25")], [1.0, 2.5, 0.25]),
        ("int", [-(2**63), 7, 2**63 - 1], [-(2**63), 7, 2**63 - 1]),
        ("numeric", [Decimal("0.10"), 3, 0.1], [Decimal("0.10"), Decimal(3), Decimal("0.1")]),
        ("bool", [True, False, None], [True, False, None]),
        ("text", ["high", "", None], ["high", "", None]),
    ],
)
def test_a_ticker_of_each_value_type_reads_back_its_points_values(
    value_type: ValueType, written: list[object], read: list[object]
) -> None:
    create_ticker(Ticker("FDEMAND", "National demand", value_type, "single", f"d_{value_type}"))

    write_points(
        "FDEMAND",
        [{"ref_ts": at(1, hour), "value": value} for hour, value in enumerate(written)],
    )

    assert query("FDEMAND").rows() == [
        {"ref_ts": at(1, hour), "value": value} for hour, value in enumerate(read)
    ]


@pytest.mark.parametrize(
    ("value_type", "wrong", "problem"),
    [
        ("int", 1.5, "FDEMAND holds int values, and 1.5 is a float, not an int"),
        ("int", 3.0, "FDEMAND holds int values, and 3.0 is a float, not an int"),
        ("int", True, "FDEMAND holds int values, and True is a bool, not an int"),
        ("int", "3", "FDEMAND holds int values, and '3' is text, not an int"),
        ("int", 2**63, f"{2**63} is too large for an int value"),
        ("numeric", "0.1", "FDEMAND holds numeric values, and '0.1' is not a number"),
        ("bool", 1, "FDEMAND holds bool values, and 1 is not true or false"),
        ("text", 1, "FDEMAND holds text values, and 1 is not text"),
    ],
)
def test_a_value_of_another_type_than_the_tickers_refuses_the_write(
    value_type: ValueType, wrong: object, problem: str
) -> None:
    create_ticker(Ticker("FDEMAND", "National demand", value_type, "single", f"d_{value_type}"))

    with pytest.raises(PointError) as refused:
        write_points("FDEMAND", [{"ref_ts": at(1, 0), "value": wrong}])

    assert refused.value.problems == [f"row 1: value: {problem}"]
    assert query("FDEMAND").rows() == []


NEW_YEARS_EVE_23H = datetime(2025, 12, 31, 23, tzinfo=SANTIAGO)


@pytest.fixture
def around_new_year(plants: Registry) -> None:
    """Site S's diesel generation at 23:00 on New Year's Eve, then at 00:00 and 12:00 on
    January 1 and 2, in Santiago."""
    write_points(
        "FPOWERGEN",
        [
            point("cl.site.s", "diesel", ref_ts, value)
            for value, ref_ts in enumerate(
                [NEW_YEARS_EVE_23H, at(1, 0), at(1, 12), at(2, 0), at(2, 12)]
            )
        ],
    )


def ref_ts_read(built: QueryBuilder) -> list[object]:
    """The `ref_ts` of the points of site S's diesel that `built` reads."""
    rows = built.filter(power_plant="cl.site.s", fuel="diesel", scenario="avg").rows()
    return [row["ref_ts"] for row in rows]


@pytest.mark.usefixtures("around_new_year")
def test_a_range_reads_from_its_start_included_until_its_end_excluded() -> None:
    assert ref_ts_read(query("FPOWERGEN").range(at(1, 0), at(2, 0))) == [at(1, 0), at(1, 12)]


@pytest.mark.usefixtures("around_new_year")
def test_a_range_may_be_open_on_either_side_or_both() -> None:
    assert ref_ts_read(query("FPOWERGEN").range(until=at(1, 12))) == [
        NEW_YEARS_EVE_23H,
        at(1, 0),
    ]
    assert ref_ts_read(query("FPOWERGEN").range(at(1, 12))) == [at(1, 12), at(2, 0), at(2, 12)]
    assert ref_ts_read(query("FPOWERGEN").range()) == ref_ts_read(query("FPOWERGEN"))
    assert len(ref_ts_read(query("FPOWERGEN"))) == 5


@pytest.mark.usefixtures("around_new_year")
def test_an_inclusive_until_reads_the_point_at_until_too() -> None:
    built = query("FPOWERGEN").range(at(1, 0), at(2, 0), until_inclusive=True)

    assert ref_ts_read(built) == [at(1, 0), at(1, 12), at(2, 0)]


@pytest.mark.usefixtures("around_new_year")
def test_plain_dates_are_local_midnights_in_time_zone_or_in_the_querys_time_zone() -> None:
    assert ref_ts_read(query("FPOWERGEN").range("2026-01-01", "2026-01-02")) == [
        at(1, 0),
        at(1, 12),
    ]
    assert ref_ts_read(query("FPOWERGEN").range(date(2026, 1, 1), date(2026, 1, 2))) == [
        at(1, 0),
        at(1, 12),
    ]
    in_utc = query("FPOWERGEN", time_zone="UTC").range("2026-01-01", "2026-01-02")
    assert ref_ts_read(in_utc) == [NEW_YEARS_EVE_23H, at(1, 0), at(1, 12)]


@pytest.mark.usefixtures("around_new_year")
def test_naive_timestamps_in_a_query_are_local_to_its_time_zone() -> None:
    assert ref_ts_read(query("FPOWERGEN").range("2026-01-01T12:00", datetime(2026, 1, 2))) == [
        at(1, 12)
    ]
    in_utc = query("FPOWERGEN", time_zone="UTC").range("2026-01-01T03:00", "2026-01-01T15:00")
    assert ref_ts_read(in_utc) == [at(1, 0)]


def test_naive_timestamps_plain_dates_and_iso_strings_are_written_in_time_zone() -> None:
    write_points(
        "FPOWERGEN",
        [
            point("cl.site.s", "diesel", datetime(2026, 1, 1, 0), 0.0),
            point("cl.site.s", "diesel", date(2026, 1, 2), 1.0),
            point("cl.site.s", "diesel", "2026-01-03", 2.0),
            point("cl.site.s", "diesel", "2026-01-04T05:00", 3.0),
            point("cl.site.s", "diesel", "2026-01-05T05:00+00:00", 4.0),
        ],
    )

    assert ref_ts_read(query("FPOWERGEN")) == [
        at(1, 0),
        at(2, 0),
        at(3, 0),
        at(4, 5),
        at(5, 2),
    ]


@pytest.mark.usefixtures("around_new_year")
def test_ref_ts_read_is_in_the_querys_time_zone_or_else_in_time_zone() -> None:
    def written(built: QueryBuilder) -> list[str]:
        return [str(ref_ts) for ref_ts in ref_ts_read(built.range(at(1, 0), at(2, 0)))]

    assert written(query("FPOWERGEN")) == [
        "2026-01-01 00:00:00-03:00",
        "2026-01-01 12:00:00-03:00",
    ]
    assert written(query("FPOWERGEN", time_zone="UTC")) == [
        "2026-01-01 03:00:00+00:00",
        "2026-01-01 15:00:00+00:00",
    ]
    assert written(query("FPOWERGEN", time_zone="Asia/Tokyo")) == [
        "2026-01-01 12:00:00+09:00",
        "2026-01-02 00:00:00+09:00",
    ]


def test_a_query_that_leaves_dimensions_out_or_names_unknown_ones_is_refused_listing_them() -> None:
    with pytest.raises(QueryError) as refused:
        query("FPOWERGEN").filter(power_plant="cl.site.s", plant="cl.site.s", source="cen").rows()

    assert refused.value.problems == [
        "every dimension needs an operation, and the dimensions fuel and scenario have none",
        "FPOWERGEN has no dimensions plant and source",
    ]
    assert str(refused.value) == (
        "the query of FPOWERGEN is refused:\n"
        "  every dimension needs an operation, and the dimensions fuel and scenario have none\n"
        "  FPOWERGEN has no dimensions plant and source"
    )


def test_the_dimensions_a_query_leaves_out_or_names_unknown_are_found_from_their_names() -> None:
    """Without reading the operations: a query's dimensions can be checked even where the query
    model can't read it, as the HTTP API's values route does."""
    ticker = get_ticker("FPOWERGEN")

    assert dimension_problems(ticker, ["power_plant", "plant", "source"]) == [
        "every dimension needs an operation, and the dimensions fuel and scenario have none",
        "FPOWERGEN has no dimensions plant and source",
    ]
    assert dimension_problems(ticker, ["power_plant", "fuel", "scenario"]) == []


def test_a_query_that_leaves_one_dimension_out_or_names_one_unknown_is_refused() -> None:
    with pytest.raises(QueryError) as refused:
        query("FPOWERGEN").filter(power_plant="cl.site.s", fuel="diesel", plant="x").rows()

    assert refused.value.problems == [
        "every dimension needs an operation, and the dimension scenario has none",
        "FPOWERGEN has no dimension plant",
    ]


def test_a_value_dimension_filtered_by_numbers_is_refused() -> None:
    built = query("FPOWERGEN").filter(power_plant=1, fuel=["diesel", 2, 3], scenario="avg")

    with pytest.raises(QueryError) as refused:
        built.rows()

    assert refused.value.problems == [
        "the dimension fuel holds text, so it can't be filtered by 2 or 3"
    ]


def test_a_query_of_a_ticker_that_does_not_exist_is_refused() -> None:
    with pytest.raises(LookupError, match="there is no ticker FPOWER"):
        query("FPOWER").rows()


def test_a_query_built_in_python_and_parsed_from_json_is_one_model_with_one_result() -> None:
    write_points(
        "FPOWERGEN",
        [
            point(plant, fuel, ref_ts, value)
            for value, (plant, fuel, ref_ts) in enumerate(
                (plant, fuel, ref_ts)
                for plant in ("cl.site.s", "cl.site.t", "cl.solar_park.p")
                for fuel in ("diesel", "coal")
                for ref_ts in (NEW_YEARS_EVE_23H, at(1, 0), at(2, 0))
            )
        ],
    )
    site_t = Site.objects.get(key="cl.site.t")

    built = (
        query("FPOWERGEN", time_zone="UTC")
        .range("2026-01-01", at(2, 0))
        .filter(power_plant=[site_t, "cl.site.s"], fuel="diesel", scenario=["avg"])
    )
    parsed = Query.model_validate_json(
        json.dumps(
            {
                "ticker": "FPOWERGEN",
                "from": "2026-01-01",
                "until": "2026-01-02T00:00:00-03:00",
                "time_zone": "UTC",
                "dimensions": {
                    "power_plant": [site_t.id, "cl.site.s"],
                    "fuel": "diesel",
                    "scenario": {"filter": ["avg"]},
                },
            }
        )
    )

    assert built.model == parsed
    assert Query.model_validate(parsed.model_dump(mode="json")) == parsed
    assert read_points(parsed).rows() == built.rows()
    assert built.rows() == [
        point("cl.site.s", "diesel", NEW_YEARS_EVE_23H, 0.0),
        point("cl.site.s", "diesel", at(1, 0), 1.0),
        point("cl.site.t", "diesel", NEW_YEARS_EVE_23H, 6.0),
        point("cl.site.t", "diesel", at(1, 0), 7.0),
    ]


def test_a_query_model_written_by_hand_is_the_model_the_builder_gives() -> None:
    by_hand = Query(
        ticker="FPOWERGEN",
        from_="2026-01-01",
        until_inclusive=False,
        dimensions={
            "power_plant": Filter(filter=("cl.site.s",)),
            "fuel": Filter(filter=("diesel", "coal")),
            "scenario": Filter(filter=("avg",)),
        },
    )

    assert (
        by_hand
        == query("FPOWERGEN")
        .range("2026-01-01")
        .filter(power_plant="cl.site.s", fuel=["diesel", "coal"], scenario="avg")
        .model
    )
    assert by_hand.model_dump(mode="json", exclude_defaults=True) == {
        "ticker": "FPOWERGEN",
        "from": "2026-01-01",
        "dimensions": {
            "power_plant": {"filter": ["cl.site.s"]},
            "fuel": {"filter": ["diesel", "coal"]},
            "scenario": {"filter": ["avg"]},
        },
    }


def test_a_query_of_the_wrong_shape_is_refused_with_every_mistake() -> None:
    with pytest.raises(ValidationError) as refused:
        Query.model_validate(
            {
                "ticker": "FPOWERGEN",
                "from": "yesterday",
                "until": 20260102,
                "until_inclusive": "yes",
                "time_zone": "Mars/Olympus_Mons",
                "dimensions": {
                    "power_plant": True,
                    "fuel": {"filter": "diesel", "keep": {}},
                    "scenario": {"filter": []},
                    "source": {"filtre": "cen"},
                    "unit": ["MWh", 1.5, None],
                },
                "colour": "blue",
            }
        )

    assert [(error["loc"], error["msg"]) for error in refused.value.errors()] == [
        (("from",), "'yesterday' is not a date or an ISO timestamp"),
        (("until",), "Input should be a valid string"),
        (("until_inclusive",), "Input should be a valid boolean"),
        (("time_zone",), "'Mars/Olympus_Mons' is not a known time zone"),
        (
            ("dimensions", "power_plant"),
            "an operation is a value or a list of values to filter by, one of the words keep or"
            " pivot, or an object that names one of filter, keep, reduce or pivot",
        ),
        (
            ("dimensions", "fuel"),
            "an operation's object names exactly one of filter, keep, reduce or pivot",
        ),
        (("dimensions", "scenario", "filter"), "a filter needs at least one value"),
        (
            ("dimensions", "source"),
            "an operation's object names exactly one of filter, keep, reduce or pivot",
        ),
        (
            ("dimensions", "unit", "filter", 1),
            "a dimension's value is text, or an entity's id or key, not 1.5",
        ),
        (
            ("dimensions", "unit", "filter", 2),
            "a dimension's value is text, or an entity's id or key, not None",
        ),
        (("colour",), "Extra inputs are not permitted"),
    ]


def test_the_builder_refuses_a_mistake_where_it_is_made() -> None:
    built = query("FPOWERGEN")

    with pytest.raises(ValidationError, match="'noon' is not a date or an ISO timestamp"):
        built.range("noon")
    with pytest.raises(ValidationError, match=r"not 2\.5"):
        built.filter(fuel=2.5)
    with pytest.raises(ValidationError, match=r"not 2\.5"):
        built.filter(fuel=["diesel", 2.5])
    with pytest.raises(ValidationError, match="'Santiago' is not a known time zone"):
        query("FPOWERGEN", time_zone="Santiago")


def statements_of(registry: Registry, read: Callable[[], object]) -> int:
    """How many SQL statements `read` runs, whatever they say."""
    statements = 0

    def count(*args: Any) -> None:
        nonlocal statements
        statements += 1

    sa.event.listen(registry.engine, "before_cursor_execute", count)
    try:
        read()
    finally:
        sa.event.remove(registry.engine, "before_cursor_execute", count)
    return statements


def test_a_query_reads_its_points_in_one_sql_statement_however_many_series_it_reads(
    plants: Registry,
) -> None:
    plant_keys = ["cl.site.s", "cl.site.t", "cl.solar_park.p"]
    fuels = ["diesel", "coal", "gas"]
    write_points(
        "FPOWERGEN",
        [
            point(plant, fuel, at(day, hour), float(hour))
            for plant in plant_keys
            for fuel in fuels
            for day in (1, 2)
            for hour in range(24)
        ],
    )
    one_series = query("FPOWERGEN").filter(power_plant="cl.site.s", fuel="coal", scenario="avg")
    nine_series = (
        query("FPOWERGEN")
        .range("2026-01-02")
        .filter(power_plant=plant_keys, fuel=fuels, scenario="avg")
    )

    definition = statements_of(plants, lambda: get_ticker("FPOWERGEN"))

    assert statements_of(plants, one_series.rows) == definition + 1
    assert statements_of(plants, nine_series.rows) == definition + 1
    assert len(nine_series.rows()) == 9 * 24


def test_a_change_to_a_ticker_waits_for_a_write_of_its_points(plants: Registry) -> None:
    with plants.engine.begin() as connection:
        PointWriter(TickerStore(connection, plants)).write(
            "FPOWERGEN", [point("cl.site.s", "diesel", at(1, 0), 1.0)]
        )
        change = in_another_session(plants, lambda: update_ticker("FPOWERGEN", unit="GWh"))
        assert diesel_of_site_s() == []  # Not committed yet.

    assert change.result(timeout=10).unit == "GWh"
    assert diesel_of_site_s() == [point("cl.site.s", "diesel", at(1, 0), 1.0)]


def test_one_transaction_may_write_points_several_times_even_after_a_refused_write(
    plants: Registry,
) -> None:
    with plants.engine.begin() as connection:
        writer = PointWriter(TickerStore(connection, plants))
        writer.write("FPOWERGEN", [point("cl.site.s", "diesel", at(1, 0), 1.0)])
        with pytest.raises(PointError):
            writer.write("FPOWERGEN", [point("cl.site.x", "diesel", at(1, 1), 2.0)])
        writer.write("FPOWERGEN", [point("cl.site.s", "diesel", at(1, 2), 3.0)])

    assert diesel_of_site_s() == [
        point("cl.site.s", "diesel", at(1, 0), 1.0),
        point("cl.site.s", "diesel", at(1, 2), 3.0),
    ]
