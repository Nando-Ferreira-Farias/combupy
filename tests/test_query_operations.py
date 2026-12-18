"""Query operations: an analyst keeps, reduces or pivots a ticker's dimensions, alone or beside
filters on the other dimensions.

The story is the hourly generation of the plants in `tests.test_points`, at 00:00 and 01:00 on
January 1, 2026 in Santiago: site S burns two liquid fuels (diesel and fuel oil) and coal, and
has a p90 scenario for diesel; site T's meter failed, so some of its points are NULL.
"""

from __future__ import annotations

import json
from typing import Any

import pandas as pd
import polars as pl
import polars.testing
import pytest
from pydantic import ValidationError

from combupy.registry import Registry
from combupy.timeseries import (
    Aggregation,
    EntityDimension,
    Filter,
    Keep,
    Operation,
    Pivot,
    Query,
    QueryError,
    Reduce,
    Ticker,
    ValueDimension,
    Values,
    ValueType,
    create_ticker,
    query,
    read_points,
    write_points,
)
from tests.test_points import at, plants, point, statements_of
from tests.testproject.models import Site

__all__ = ["plants"]  # The fixture, imported for pytest to find here.

pytestmark = pytest.mark.usefixtures("plants", "generation")

OUT_OF_RANGE = "is out of range: an instant is between the years 1 and 9999, in UTC"
"""What an instant beyond those a timestamp holds is, after its text."""


@pytest.fixture
def generation(plants: Registry) -> None:
    """Site S's and site T's generation at 00:00 and 01:00 on January 1."""
    write_points(
        "FPOWERGEN",
        [
            point(plant, fuel, at(1, hour), value, scenario)
            for plant, fuel, scenario, values in [
                ("cl.site.s", "diesel", "avg", (1.0, 2.0)),
                ("cl.site.s", "fuel_oil", "avg", (10.0, 20.0)),
                ("cl.site.s", "coal", "avg", (100.0, 200.0)),
                ("cl.site.s", "diesel", "p90", (3.0, 4.0)),
                ("cl.site.t", "diesel", "avg", (5.0, None)),
                ("cl.site.t", "coal", "avg", (None, None)),
            ]
            for hour, value in enumerate(values)
        ],
    )


def site_s(fuel: str, hour: int, value: object, scenario: str = "avg") -> dict[str, Any]:
    """A point of site S's generation at `hour` on January 1."""
    return point("cl.site.s", fuel, at(1, hour), value, scenario)


def test_keeping_a_dimension_reads_each_of_its_values_as_its_own_rows() -> None:
    rows = query("FPOWERGEN").filter(power_plant="cl.site.s", scenario="avg").keep("fuel").rows()

    assert rows == [
        site_s("coal", 0, 100.0),
        site_s("coal", 1, 200.0),
        site_s("diesel", 0, 1.0),
        site_s("diesel", 1, 2.0),
        site_s("fuel_oil", 0, 10.0),
        site_s("fuel_oil", 1, 20.0),
    ]


def test_keeping_a_dimension_may_include_or_exclude_some_of_its_values() -> None:
    of_site_s = query("FPOWERGEN").filter(power_plant="cl.site.s", scenario="avg")
    liquid_fuels = [
        site_s("diesel", 0, 1.0),
        site_s("diesel", 1, 2.0),
        site_s("fuel_oil", 0, 10.0),
        site_s("fuel_oil", 1, 20.0),
    ]

    assert of_site_s.keep("fuel", include=["diesel", "fuel_oil", "gas"]).rows() == liquid_fuels
    assert of_site_s.keep("fuel", exclude="coal").rows() == liquid_fuels


def test_keeping_every_dimension_reads_every_point() -> None:
    rows = query("FPOWERGEN").keep("power_plant", "fuel", "scenario").rows()

    assert rows == [
        site_s("coal", 0, 100.0),
        site_s("coal", 1, 200.0),
        site_s("diesel", 0, 1.0),
        site_s("diesel", 1, 2.0),
        site_s("diesel", 0, 3.0, "p90"),
        site_s("diesel", 1, 4.0, "p90"),
        site_s("fuel_oil", 0, 10.0),
        site_s("fuel_oil", 1, 20.0),
        point("cl.site.t", "coal", at(1, 0), None),
        point("cl.site.t", "coal", at(1, 1), None),
        point("cl.site.t", "diesel", at(1, 0), 5.0),
        point("cl.site.t", "diesel", at(1, 1), None),
    ]


def test_an_entity_dimension_kept_includes_or_excludes_entities_by_entity_id_or_key() -> None:
    site_t = Site.objects.get(key="cl.site.t")
    only_site_t = [
        point("cl.site.t", "diesel", at(1, 0), 5.0),
        point("cl.site.t", "diesel", at(1, 1), None),
    ]
    diesel = query("FPOWERGEN").filter(fuel="diesel", scenario="avg")

    assert diesel.keep("power_plant", include=[site_t]).rows() == only_site_t
    assert diesel.keep("power_plant", include=site_t.id).rows() == only_site_t
    assert diesel.keep("power_plant", exclude=["cl.site.s", "cl.solar_park.p"]).rows() == (
        only_site_t
    )


def test_summing_a_plants_two_liquid_fuels_with_reduce_gives_one_series() -> None:
    rows = (
        query("FPOWERGEN")
        .filter(power_plant="cl.site.s", scenario="avg")
        .reduce("sum", "fuel", include=["diesel", "fuel_oil"])
        .rows()
    )

    assert rows == [
        {"power_plant": "cl.site.s", "scenario": "avg", "ref_ts": at(1, 0), "value": 11.0},
        {"power_plant": "cl.site.s", "scenario": "avg", "ref_ts": at(1, 1), "value": 22.0},
    ]


def fuels_reduced(at_0h: object, at_1h: object, plant: str = "cl.site.s") -> list[dict[str, Any]]:
    """The rows of a plant's avg generation with its fuels reduced: the value at 00:00, then
    at 01:00."""
    return [
        {"power_plant": plant, "scenario": "avg", "ref_ts": at(1, 0), "value": at_0h},
        {"power_plant": plant, "scenario": "avg", "ref_ts": at(1, 1), "value": at_1h},
    ]


@pytest.mark.parametrize(
    ("aggregation", "every_fuel", "only_coal", "but_coal"),
    [
        ("sum", (111.0, 222.0), (100.0, 200.0), (11.0, 22.0)),
        ("mean", (37.0, 74.0), (100.0, 200.0), (5.5, 11.0)),
        ("min", (1.0, 2.0), (100.0, 200.0), (1.0, 2.0)),
        ("max", (100.0, 200.0), (100.0, 200.0), (10.0, 20.0)),
        ("count", (3, 3), (1, 1), (2, 2)),
    ],
)
def test_reducing_a_dimension_aggregates_all_its_values_or_the_included_or_not_excluded_ones(
    aggregation: Aggregation,
    every_fuel: tuple[object, object],
    only_coal: tuple[object, object],
    but_coal: tuple[object, object],
) -> None:
    of_site_s = query("FPOWERGEN").filter(power_plant="cl.site.s", scenario="avg")

    assert of_site_s.reduce(aggregation, "fuel").rows() == fuels_reduced(*every_fuel)
    assert of_site_s.reduce(aggregation, "fuel", include="coal").rows() == fuels_reduced(*only_coal)
    assert of_site_s.reduce(aggregation, "fuel", exclude=["coal"]).rows() == fuels_reduced(
        *but_coal
    )


@pytest.mark.parametrize(
    ("aggregation", "at_0h"),
    [("sum", 5.0), ("mean", 5.0), ("min", 5.0), ("max", 5.0), ("count", 1)],
)
def test_a_reduction_ignores_null_points_and_gives_null_when_every_point_is_null(
    aggregation: Aggregation, at_0h: object
) -> None:
    rows = (
        query("FPOWERGEN")
        .filter(power_plant="cl.site.t", scenario="avg")
        .reduce(aggregation, "fuel")
        .rows()
    )

    assert rows == fuels_reduced(at_0h, None, plant="cl.site.t")


@pytest.mark.parametrize("value_type", ["bool", "text"])
def test_reducing_a_ticker_whose_values_are_not_numbers_is_refused(value_type: ValueType) -> None:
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
        query("FSTATUS").reduce("count", "power_plant").reduce("max", "source").rows()

    assert refused.value.problems == [
        f"the dimension power_plant can't be reduced, since FSTATUS holds {value_type} values,"
        " not numbers",
        f"the dimension source can't be reduced, since FSTATUS holds {value_type} values,"
        " not numbers",
    ]


@pytest.mark.parametrize(
    ("aggregation", "value"),
    [("sum", 3), ("mean", 1.5), ("min", 1), ("max", 2), ("count", 2)],
)
def test_an_int_tickers_values_reduce_to_ints_but_for_their_mean_which_is_a_float(
    aggregation: Aggregation, value: object
) -> None:
    create_ticker(
        Ticker(
            "FUNITS",
            "Units online",
            "int",
            "single",
            "units",
            dimensions=[ValueDimension("block")],
        )
    )
    write_points(
        "FUNITS",
        [
            {"block": "a", "ref_ts": at(1, 0), "value": 1},
            {"block": "b", "ref_ts": at(1, 0), "value": 2},
        ],
    )

    [row] = query("FUNITS").reduce(aggregation, "block").rows()

    assert row == {"ref_ts": at(1, 0), "value": value}
    assert type(row["value"]) is type(value)


def test_reducing_every_dimension_aggregates_every_point_at_each_ref_ts() -> None:
    rows = query("FPOWERGEN").reduce("sum", "power_plant", "fuel", "scenario").rows()

    assert rows == [{"ref_ts": at(1, 0), "value": 119.0}, {"ref_ts": at(1, 1), "value": 226.0}]


@pytest.mark.parametrize(
    ("aggregation", "values"),
    [("mean", [29.0, 74.0]), ("count", [4, 3])],
)
def test_dimensions_reduced_with_one_aggregation_aggregate_all_their_points_at_once(
    aggregation: Aggregation, values: list[object]
) -> None:
    rows = query("FPOWERGEN").filter(scenario="avg").reduce(aggregation, "power_plant", "fuel")

    # At 00:00, the points 1, 10, 100 and 5, and at 01:00, 2, 20 and 200: NULL points are skipped.
    assert rows.rows() == [
        {"scenario": "avg", "ref_ts": at(1, hour), "value": value}
        for hour, value in enumerate(values)
    ]


def test_dimensions_reduced_with_different_aggregations_are_reduced_in_the_tickers_order() -> None:
    rows = (
        query("FPOWERGEN")
        .filter(scenario="avg")
        .reduce("sum", "fuel")
        .reduce("max", "power_plant")
        .rows()
    )

    # The largest plant of each fuel (diesel 5, fuel oil 10, coal 100), then their sum.
    assert rows[0] == {"scenario": "avg", "ref_ts": at(1, 0), "value": 115.0}


def test_pivoting_a_dimension_turns_each_of_its_values_into_a_column() -> None:
    result = query("FPOWERGEN").filter(power_plant="cl.site.s", scenario="avg").pivot("fuel").read()

    assert result.names == ("power_plant", "scenario", "ref_ts", "coal", "diesel", "fuel_oil")
    assert result.rows() == [
        {
            "power_plant": "cl.site.s",
            "scenario": "avg",
            "ref_ts": at(1, 0),
            "coal": 100.0,
            "diesel": 1.0,
            "fuel_oil": 10.0,
        },
        {
            "power_plant": "cl.site.s",
            "scenario": "avg",
            "ref_ts": at(1, 1),
            "coal": 200.0,
            "diesel": 2.0,
            "fuel_oil": 20.0,
        },
    ]
    assert result.columns == {
        "coal": {"fuel": "coal"},
        "diesel": {"fuel": "diesel"},
        "fuel_oil": {"fuel": "fuel_oil"},
    }


def test_pivoting_two_dimensions_names_columns_by_their_values_joined_in_dimension_order() -> None:
    result = query("FPOWERGEN").filter(power_plant="cl.site.s").pivot("scenario", "fuel").read()

    assert result.names == (
        "power_plant",
        "ref_ts",
        "coal|avg",
        "diesel|avg",
        "diesel|p90",
        "fuel_oil|avg",
    )
    assert result.records == [
        ("cl.site.s", at(1, 0), 100.0, 1.0, 3.0, 10.0),
        ("cl.site.s", at(1, 1), 200.0, 2.0, 4.0, 20.0),
    ]
    assert result.columns == {
        "coal|avg": {"fuel": "coal", "scenario": "avg"},
        "diesel|avg": {"fuel": "diesel", "scenario": "avg"},
        "diesel|p90": {"fuel": "diesel", "scenario": "p90"},
        "fuel_oil|avg": {"fuel": "fuel_oil", "scenario": "avg"},
    }
    assert list(result.columns["diesel|p90"]) == ["fuel", "scenario"]


def test_pivoting_may_include_or_exclude_values_and_a_column_without_a_point_reads_none() -> None:
    by_plant = query("FPOWERGEN").filter(scenario="avg").keep("power_plant")
    liquid_fuels = [
        ("cl.site.s", "avg", at(1, 0), 1.0, 10.0),
        ("cl.site.s", "avg", at(1, 1), 2.0, 20.0),
        ("cl.site.t", "avg", at(1, 0), 5.0, None),  # Site T burns no fuel oil.
        ("cl.site.t", "avg", at(1, 1), None, None),
    ]

    included = by_plant.pivot("fuel", include=["diesel", "fuel_oil"]).read()
    excluded = by_plant.pivot("fuel", exclude="coal").read()

    assert included.names == ("power_plant", "scenario", "ref_ts", "diesel", "fuel_oil")
    assert included.records == liquid_fuels
    assert excluded == included


def test_pivoting_an_entity_dimension_names_columns_by_entity_key() -> None:
    site_t = Site.objects.get(key="cl.site.t")
    diesel = query("FPOWERGEN").filter(fuel="diesel", scenario="avg")

    included = diesel.pivot("power_plant", include=["cl.site.s", site_t]).read()
    excluded = diesel.pivot("power_plant", exclude=site_t.id).read()

    assert included.names == ("fuel", "scenario", "ref_ts", "cl.site.s", "cl.site.t")
    assert included.records == [
        ("diesel", "avg", at(1, 0), 1.0, 5.0),
        ("diesel", "avg", at(1, 1), 2.0, None),
    ]
    assert included.columns == {
        "cl.site.s": {"power_plant": "cl.site.s"},
        "cl.site.t": {"power_plant": "cl.site.t"},
    }
    assert excluded.names == ("fuel", "scenario", "ref_ts", "cl.site.s")


def test_a_dimension_is_pivoted_after_the_others_are_reduced() -> None:
    result = (
        query("FPOWERGEN").filter(scenario="avg").reduce("sum", "power_plant").pivot("fuel").read()
    )

    assert result.names == ("scenario", "ref_ts", "coal", "diesel", "fuel_oil")
    assert result.records == [
        ("avg", at(1, 0), 100.0, 6.0, 10.0),
        ("avg", at(1, 1), 200.0, 2.0, 20.0),
    ]


def test_pivoting_every_dimension_reads_a_row_per_ref_ts() -> None:
    result = query("FPOWERGEN").pivot("power_plant", "fuel", "scenario").read()

    assert result.names == (
        "ref_ts",
        "cl.site.s|coal|avg",
        "cl.site.s|diesel|avg",
        "cl.site.s|diesel|p90",
        "cl.site.s|fuel_oil|avg",
        "cl.site.t|coal|avg",
        "cl.site.t|diesel|avg",
    )
    assert result.records == [
        (at(1, 0), 100.0, 1.0, 3.0, 10.0, None, 5.0),
        (at(1, 1), 200.0, 2.0, 4.0, 20.0, None, None),
    ]


def test_pivoting_values_that_would_name_two_columns_alike_is_refused() -> None:
    write_points(
        "FPOWERGEN",
        [
            point("cl.solar_park.p", "solar|pv", at(1, 0), 1.0, scenario="avg"),
            point("cl.solar_park.p", "solar", at(1, 0), 2.0, scenario="pv|avg"),
            point("cl.solar_park.p", "ref_ts", at(1, 0), 3.0, scenario="p90"),
        ],
    )
    of_park_p = query("FPOWERGEN").filter(power_plant="cl.solar_park.p")

    with pytest.raises(QueryError) as refused:
        of_park_p.pivot("fuel", "scenario").read()
    with pytest.raises(QueryError) as refused_too:
        of_park_p.filter(scenario="p90").pivot("fuel").read()

    assert refused.value.problems == ["pivoting gives more than one column solar|pv|avg"]
    assert refused_too.value.problems == ["pivoting gives more than one column ref_ts"]


def test_each_operation_built_in_python_and_parsed_from_json_is_one_model_with_one_result() -> None:
    built = (
        query("FPOWERGEN")
        .pivot("power_plant", exclude="cl.solar_park.p")
        .reduce("sum", "fuel", include=["diesel", "fuel_oil"])
        .keep("scenario")
    )
    parsed = Query.model_validate_json(
        json.dumps(
            {
                "ticker": "FPOWERGEN",
                "dimensions": {
                    "power_plant": {"pivot": {"exclude": ["cl.solar_park.p"]}},
                    "fuel": {"reduce": "sum", "include": ["diesel", "fuel_oil"]},
                    "scenario": "keep",
                },
            }
        )
    )
    by_hand = Query(
        ticker="FPOWERGEN",
        dimensions={
            "power_plant": Pivot(pivot=Values(exclude=("cl.solar_park.p",))),
            "fuel": Reduce(reduce="sum", include=("diesel", "fuel_oil")),
            "scenario": Keep(keep=Values()),
        },
    )

    assert built.model == parsed == by_hand
    assert Query.model_validate(parsed.model_dump(mode="json")) == parsed
    assert parsed.model_dump(mode="json", exclude_defaults=True)["dimensions"] == {
        "power_plant": {"pivot": {"exclude": ["cl.solar_park.p"]}},
        "fuel": {"reduce": "sum", "include": ["diesel", "fuel_oil"]},
        "scenario": {"keep": {}},
    }
    assert read_points(parsed) == built.read()
    assert built.read().records == [
        ("avg", at(1, 0), 11.0, 5.0),
        ("avg", at(1, 1), 22.0, None),
        ("p90", at(1, 0), 3.0, None),
        ("p90", at(1, 1), 4.0, None),
    ]


@pytest.mark.parametrize(
    ("operation", "model"),
    [
        ("keep", Keep(keep=Values())),
        ({"keep": {"include": "diesel"}}, Keep(keep=Values(include=("diesel",)))),
        ("pivot", Pivot(pivot=Values())),
        ({"pivot": {"exclude": ["coal", 7]}}, Pivot(pivot=Values(exclude=("coal", 7)))),
        ({"reduce": "mean"}, Reduce(reduce="mean")),
        ({"reduce": "max", "exclude": "coal"}, Reduce(reduce="max", exclude=("coal",))),
        (["keep"], Filter(filter=("keep",))),
        ({"filter": "pivot"}, Filter(filter=("pivot",))),
    ],
)
def test_an_operations_short_json_form_reads_as_its_object_form(
    operation: object, model: Operation
) -> None:
    parsed = Query.model_validate({"ticker": "FPOWERGEN", "dimensions": {"fuel": operation}})

    assert parsed.dimensions == {"fuel": model}


def test_an_entity_id_beyond_a_bigint_is_refused_where_it_is() -> None:
    with pytest.raises(ValidationError) as refused:
        Query.model_validate(
            {
                "ticker": "FPOWERGEN",
                "dimensions": {"power_plant": 2**63, "fuel": {"keep": {"exclude": [-(2**63) - 1]}}},
            }
        )

    assert [(error["loc"], error["msg"]) for error in refused.value.errors()] == [
        (
            ("dimensions", "power_plant", "filter", 0),
            "an entity's id is a 64-bit integer, and 9223372036854775808 is beyond its range",
        ),
        (
            ("dimensions", "fuel", "keep", "exclude", 0),
            "an entity's id is a 64-bit integer, and -9223372036854775809 is beyond its range",
        ),
    ]


def test_operations_of_the_wrong_shape_are_refused_with_every_mistake() -> None:
    with pytest.raises(ValidationError) as refused:
        Query.model_validate(
            {
                "ticker": "FPOWERGEN",
                "dimensions": {
                    "a": {"keep": {"include": ["diesel"], "exclude": ["coal"]}},
                    "b": {"pivot": {"include": []}},
                    "c": {"reduce": "median"},
                    "d": {"reduce": "sum", "keep": {}},
                    "e": {"keep": {"only": "diesel"}},
                    "f": {"pivot": "fuel"},
                    "g": {"reduce": "sum", "exclude": [True]},
                },
            }
        )

    assert [(error["loc"], error["msg"]) for error in refused.value.errors()] == [
        (("dimensions", "a", "keep"), "values are either included or excluded, not both"),
        (("dimensions", "b", "pivot", "include"), "an include needs at least one value"),
        (
            ("dimensions", "c", "reduce"),
            "Input should be 'sum', 'mean', 'min', 'max' or 'count'",
        ),
        (
            ("dimensions", "d"),
            "an operation's object names exactly one of filter, keep, reduce or pivot",
        ),
        (("dimensions", "e", "keep", "only"), "Extra inputs are not permitted"),
        (("dimensions", "f", "pivot"), "Input should be a valid dictionary or instance of Values"),
        (
            ("dimensions", "g", "exclude", 0),
            "a dimension's value is text, or an entity's id or key, not True",
        ),
    ]


def test_an_instant_beyond_the_years_a_timestamp_holds_is_refused() -> None:
    with pytest.raises(
        ValidationError,
        match=f"'0001-01-01T00:00:00\\+14:00' {OUT_OF_RANGE}",
    ):
        query("FPOWERGEN").range("0001-01-01T00:00:00+14:00")
    # The first local day of year 1 east of UTC starts in year 0, which no timestamp holds.
    east = query("FPOWERGEN", time_zone="Asia/Tokyo").range("0001-01-01")
    with pytest.raises(QueryError) as refused:
        east.keep("power_plant").keep("fuel").keep("scenario").rows()

    assert refused.value.problems == [f"from: '0001-01-01' {OUT_OF_RANGE}"]


def test_a_value_dimension_kept_reduced_or_pivoted_with_numbers_is_refused() -> None:
    built = (
        query("FPOWERGEN")
        .keep("power_plant", include=[1, 2])
        .pivot("fuel", include=["diesel", 2])
        .reduce("sum", "scenario", exclude=[3, 4])
    )

    with pytest.raises(QueryError) as refused:
        built.rows()

    assert refused.value.problems == [
        "the dimension fuel holds text, so it can't include 2",
        "the dimension scenario holds text, so it can't exclude 3 or 4",
    ]


def test_a_query_that_reduces_and_pivots_reads_in_one_sql_statement(plants: Registry) -> None:
    filtered = query("FPOWERGEN").filter(power_plant="cl.site.s", fuel="coal", scenario="avg")
    reduced_and_pivoted = (
        query("FPOWERGEN").reduce("sum", "power_plant").reduce("max", "scenario").pivot("fuel")
    )

    assert statements_of(plants, reduced_and_pivoted.rows) == statements_of(plants, filtered.rows)


def test_a_pivoted_result_converts_to_a_pandas_or_a_polars_frame_with_its_columns() -> None:
    result = query("FPOWERGEN").filter(scenario="avg").keep("power_plant").pivot("fuel").read()
    columns: dict[str, list[Any]] = {
        "power_plant": ["cl.site.s", "cl.site.s", "cl.site.t", "cl.site.t"],
        "scenario": ["avg", "avg", "avg", "avg"],
        "ref_ts": [at(1, 0), at(1, 1), at(1, 0), at(1, 1)],
        "coal": [100.0, 200.0, None, None],
        "diesel": [1.0, 2.0, 5.0, None],
        "fuel_oil": [10.0, 20.0, None, None],
    }

    pd.testing.assert_frame_equal(
        result.to_pandas(),
        pd.DataFrame(
            columns
            | {"ref_ts": pd.Series(columns["ref_ts"], dtype="datetime64[us, America/Santiago]")}
        ).astype({"coal": "float64", "diesel": "float64", "fuel_oil": "float64"}),
    )
    polars.testing.assert_frame_equal(
        result.to_polars(),
        pl.DataFrame(
            columns
            | {"ref_ts": pl.Series(columns["ref_ts"], dtype=pl.Datetime("us", "America/Santiago"))}
        ),
    )
