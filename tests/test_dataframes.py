"""DataFrames: a data engineer writes a ticker's points from a pandas or a polars DataFrame in long
format, as from rows, and an analyst reads query results as DataFrames.

The story is the hourly power generation of `tests.test_points`, in America/Santiago.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pandas as pd
import polars as pl
import polars.testing
import pytest

from combupy.timeseries import (
    Aggregation,
    PointError,
    QueryBuilder,
    QueryResult,
    Ticker,
    ValueDimension,
    ValueType,
    create_ticker,
    query,
    write_points,
)
from tests.test_points import at, plants, point  # noqa: F401 (plants is a fixture)

pytestmark = pytest.mark.usefixtures("plants")


GENERATION_COLUMNS: dict[str, list[Any]] = {
    "power_plant": ["cl.site.s", "cl.site.s", "cl.site.s", "cl.site.t"],
    "fuel": ["diesel", "diesel", "coal", "diesel"],
    "scenario": ["avg", "avg", "avg", "avg"],
    "ref_ts": [datetime(2026, 1, 1, hour) for hour in (0, 1, 0, 0)],
    "value": [10.0, None, 80.0, 3.5],
}
"""Points of the generation ticker, column by column, as a loader holds them: naive timestamps
local to TIME_ZONE, and a value known to be missing."""


def as_rows(columns: dict[str, list[Any]]) -> list[dict[str, Any]]:
    """The rows of `columns`."""
    by_row = zip(*columns.values(), strict=True)
    return [dict(zip(columns, values, strict=True)) for values in by_row]


@pytest.mark.parametrize(
    "written",
    [
        pytest.param(as_rows, id="rows"),
        pytest.param(pd.DataFrame, id="pandas"),
        pytest.param(pl.DataFrame, id="polars"),
    ],
)
def test_the_same_points_written_from_rows_pandas_or_polars_read_back_the_same(
    written: Callable[[dict[str, list[Any]]], Any],
) -> None:
    write_points("FPOWERGEN", written(GENERATION_COLUMNS))

    rows = (
        query("FPOWERGEN")
        .filter(power_plant=["cl.site.s", "cl.site.t"], fuel=["diesel", "coal"], scenario="avg")
        .rows()
    )

    assert rows == [
        point("cl.site.s", "coal", at(1, 0), 80.0),
        point("cl.site.s", "diesel", at(1, 0), 10.0),
        point("cl.site.s", "diesel", at(1, 1), None),
        point("cl.site.t", "diesel", at(1, 0), 3.5),
    ]


def diesel_of_site_s(*values: object) -> dict[str, list[Any]]:
    """Site S's diesel generation in the average scenario, column by column, at 00:00, 01:00 and
    so on on January 1, in Santiago, one hour per value."""
    hours = range(len(values))
    return {
        "power_plant": ["cl.site.s" for _ in hours],
        "fuel": ["diesel" for _ in hours],
        "scenario": ["avg" for _ in hours],
        "ref_ts": [at(1, hour) for hour in hours],
        "value": list(values),
    }


@pytest.mark.parametrize(
    "frame",
    [
        pytest.param(pd.DataFrame(diesel_of_site_s(1.0, float("nan"))), id="pandas NaN"),
        pytest.param(
            pd.DataFrame(diesel_of_site_s(1.0, pd.NA)).astype({"value": "Float64"}),
            id="pandas NA",
        ),
        pytest.param(pl.DataFrame(diesel_of_site_s(1.0, None)), id="polars null"),
        pytest.param(pl.DataFrame(diesel_of_site_s(1.0, float("nan"))), id="polars NaN"),
    ],
)
def test_a_missing_value_in_a_frame_is_a_point_known_to_be_missing(frame: Any) -> None:
    write_points("FPOWERGEN", frame)

    assert query("FPOWERGEN").filter(
        power_plant="cl.site.s", fuel="diesel", scenario="avg"
    ).rows() == [
        point("cl.site.s", "diesel", at(1, 0), 1.0),
        point("cl.site.s", "diesel", at(1, 1), None),
    ]


@pytest.mark.parametrize("package", [pd, pl])
def test_a_frame_missing_a_ref_ts_or_a_dimensions_value_refuses_the_write(package: Any) -> None:
    columns = diesel_of_site_s(1.0, 2.0)
    columns["ref_ts"][1] = None
    columns["fuel"][1] = None

    with pytest.raises(PointError) as refused:
        write_points("FPOWERGEN", package.DataFrame(columns))

    assert refused.value.problems == [
        "row 2: fuel: a value is required",
        "row 2: ref_ts: a value is required",
    ]
    assert (
        query("FPOWERGEN").filter(power_plant="cl.site.s", fuel="diesel", scenario="avg").rows()
        == []
    )


COLUMNS = "FPOWERGEN's columns are power_plant, fuel, scenario, ref_ts and value"


@pytest.mark.parametrize("package", [pd, pl])
def test_a_frame_with_missing_or_unknown_columns_refuses_the_write(package: Any) -> None:
    columns = diesel_of_site_s(1.0)
    del columns["fuel"], columns["scenario"]
    columns["source"] = ["cen"]

    with pytest.raises(PointError) as refused:
        write_points("FPOWERGEN", package.DataFrame(columns))

    assert refused.value.problems == [
        "the columns fuel and scenario are missing",
        f"the column source is unknown: {COLUMNS}",
    ]


def test_a_pandas_frame_with_a_column_twice_refuses_the_write() -> None:
    frame = pd.DataFrame(diesel_of_site_s(1.0))
    twice = pd.concat([frame, frame[["value"]]], axis="columns")

    with pytest.raises(PointError) as refused:
        write_points("FPOWERGEN", twice)

    assert refused.value.problems == ["the column value is given twice"]


VALUES_OF_EACH_TYPE: list[Any] = [
    pytest.param("float", pd.Series([1.5, float("nan")]), pl.Series([1.5, None]), [1.5, None]),
    pytest.param(
        "int",
        pd.Series([-(2**63), 2**63 - 1]),
        pl.Series([-(2**63), 2**63 - 1]),
        [-(2**63), 2**63 - 1],
    ),
    pytest.param(
        "numeric",
        pd.Series([Decimal("0.10"), None]),
        pl.Series([Decimal("0.10"), None]),
        [Decimal("0.10"), None],
    ),
    pytest.param(
        "bool", pd.Series([True, None], dtype="boolean"), pl.Series([True, None]), [True, None]
    ),
    pytest.param("text", pd.Series(["high", None]), pl.Series(["high", None]), ["high", None]),
]
"""For each value type: a pandas column of values, the same values in polars, and the values
read back."""


@pytest.mark.parametrize("package", ["pandas", "polars"])
@pytest.mark.parametrize(("value_type", "in_pandas", "in_polars", "read"), VALUES_OF_EACH_TYPE)
def test_a_frame_of_values_of_each_type_reads_back_its_points_values(
    package: str, value_type: ValueType, in_pandas: Any, in_polars: Any, read: list[Any]
) -> None:
    create_ticker(Ticker("FDEMAND", "National demand", value_type, "single", f"d_{value_type}"))
    ref_ts = [at(1, 0), at(1, 1)]
    columns = {"ref_ts": ref_ts, "value": in_pandas if package == "pandas" else in_polars}

    write_points("FDEMAND", pd.DataFrame(columns) if package == "pandas" else pl.DataFrame(columns))

    assert query("FDEMAND").rows() == [
        {"ref_ts": ref_ts, "value": value} for ref_ts, value in zip(ref_ts, read, strict=True)
    ]


def diesel_read_in(time_zone: str | None = None) -> QueryResult:
    """The diesel generation of the generation columns, read in `time_zone`."""
    write_points("FPOWERGEN", as_rows(GENERATION_COLUMNS))
    return (
        query("FPOWERGEN", time_zone=time_zone)
        .filter(power_plant=["cl.site.s", "cl.site.t"], fuel="diesel", scenario="avg")
        .read()
    )


def test_a_result_as_a_pandas_frame_has_its_rows_columns_and_values_in_its_time_zone() -> None:
    result = diesel_read_in()

    pd.testing.assert_frame_equal(
        result.to_pandas(),
        pd.DataFrame(
            {
                "power_plant": ["cl.site.s", "cl.site.s", "cl.site.t"],
                "fuel": ["diesel", "diesel", "diesel"],
                "scenario": ["avg", "avg", "avg"],
                "ref_ts": pd.Series(
                    [at(1, 0), at(1, 1), at(1, 0)], dtype="datetime64[us, America/Santiago]"
                ),
                "value": [10.0, float("nan"), 3.5],
            }
        ),
    )
    assert list(result.to_pandas().columns) == list(result.names)


def test_a_result_as_a_polars_frame_has_its_rows_columns_and_values_in_its_time_zone() -> None:
    result = diesel_read_in("UTC")

    polars.testing.assert_frame_equal(
        result.to_polars(),
        pl.DataFrame(
            {
                "power_plant": ["cl.site.s", "cl.site.s", "cl.site.t"],
                "fuel": ["diesel", "diesel", "diesel"],
                "scenario": ["avg", "avg", "avg"],
                "ref_ts": pl.Series(
                    [datetime(2026, 1, 1, hour, tzinfo=UTC) for hour in (3, 4, 3)],
                    dtype=pl.Datetime("us", "UTC"),
                ),
                "value": [10.0, None, 3.5],
            }
        ),
    )


@pytest.mark.parametrize(
    ("value_type", "values", "in_pandas", "in_polars"),
    [
        ("float", [1.5, None], "float64", pl.Float64),
        ("int", [2**63 - 1, None], "Int64", pl.Int64),
        ("numeric", [Decimal("0.10"), None], "object", pl.Decimal(38, 2)),
        ("bool", [True, None], "boolean", pl.Boolean),
        ("text", ["high", None], "str", pl.String),
    ],
)
def test_a_results_values_keep_their_type_and_missing_values_in_a_frame(
    value_type: ValueType, values: list[Any], in_pandas: str, in_polars: pl.DataType
) -> None:
    create_ticker(Ticker("FDEMAND", "National demand", value_type, "single", f"d_{value_type}"))
    write_points(
        "FDEMAND",
        [{"ref_ts": at(1, 0), "value": values[0]}, {"ref_ts": at(1, 1), "value": values[1]}],
    )

    result = query("FDEMAND").read()

    pd.testing.assert_frame_equal(
        result.to_pandas(),
        pd.DataFrame(
            {
                "ref_ts": pd.Series([at(1, 0), at(1, 1)], dtype="datetime64[us, America/Santiago]"),
                "value": pd.Series(values, dtype=in_pandas),
            }
        ),
    )
    polars.testing.assert_frame_equal(
        result.to_polars(),
        pl.DataFrame(
            {
                "ref_ts": pl.Series(
                    [at(1, 0), at(1, 1)], dtype=pl.Datetime("us", "America/Santiago")
                ),
                "value": pl.Series(values, dtype=in_polars),
            }
        ),
    )


def test_a_result_with_no_points_is_an_empty_frame_typed_as_the_tickers_columns() -> None:
    result = (
        query("FPOWERGEN").filter(power_plant="cl.site.s", fuel="diesel", scenario="avg").read()
    )

    assert result.to_pandas().dtypes.to_dict() == {
        "power_plant": "str",
        "fuel": "str",
        "scenario": "str",
        "ref_ts": "datetime64[us, America/Santiago]",
        "value": "float64",
    }
    assert len(result.to_pandas()) == 0
    assert result.to_polars().schema == pl.Schema(
        {
            "power_plant": pl.String(),
            "fuel": pl.String(),
            "scenario": pl.String(),
            "ref_ts": pl.Datetime("us", "America/Santiago"),
            "value": pl.Float64(),
        }
    )
    assert len(result.to_polars()) == 0


def test_a_column_of_only_missing_values_is_typed_as_the_tickers_values() -> None:
    create_ticker(Ticker("FDEMAND", "National demand", "int", "single", "d_int"))
    write_points("FDEMAND", [{"ref_ts": at(1, 0), "value": None}])

    result = query("FDEMAND").read()

    assert result.to_pandas()["value"].dtype == "Int64"
    assert result.to_polars().schema["value"] == pl.Int64


def reduced(built: QueryBuilder, aggregation: Aggregation) -> QueryBuilder:
    return built.reduce(aggregation, "region")


def resampled(built: QueryBuilder, aggregation: Aggregation) -> QueryBuilder:
    return built.keep("region").resample("1 day", aggregation)


@pytest.mark.parametrize("aggregated", [reduced, resampled])
@pytest.mark.parametrize(
    ("value_type", "aggregation", "dtype", "polars_type"),
    [
        ("float", "count", "Int64", pl.Int64),
        ("int", "mean", "float64", pl.Float64),
        ("numeric", "mean", "object", pl.Decimal(scale=0)),
        ("int", "sum", "Int64", pl.Int64),
    ],
)
def test_an_aggregated_column_without_values_is_typed_as_its_aggregation_gives(
    aggregated: Callable[[QueryBuilder, Aggregation], QueryBuilder],
    value_type: ValueType,
    aggregation: Aggregation,
    dtype: str,
    polars_type: pl.DataType,
) -> None:
    create_ticker(
        Ticker(
            "FDEMAND", "Demand", value_type, "single", f"d_{value_type}", [ValueDimension("region")]
        )
    )
    write_points("FDEMAND", [{"region": "north", "ref_ts": at(1, 0), "value": None}])
    only_nulls = aggregated(query("FDEMAND"), aggregation).read()
    no_points = aggregated(query("FDEMAND").range("2027-01-01"), aggregation).read()

    for result in (only_nulls, no_points):
        assert result.to_pandas()["value"].dtype == dtype
        assert result.to_polars().schema["value"] == polars_type
    assert len(only_nulls.records) == 1
    assert len(no_points.records) == 0


@pytest.mark.parametrize(
    ("package", "convert"), [("pandas", QueryResult.to_pandas), ("polars", QueryResult.to_polars)]
)
def test_a_result_as_a_frame_of_a_package_that_is_missing_fails_naming_it(
    monkeypatch: pytest.MonkeyPatch, package: str, convert: Callable[[QueryResult], object]
) -> None:
    result = diesel_read_in()
    monkeypatch.setitem(sys.modules, package, None)  # As if it weren't installed.

    with pytest.raises(ModuleNotFoundError) as missing:
        convert(result)

    assert str(missing.value) == (
        f"a {package} DataFrame needs {package}, which is missing: install {package}"
    )


WITHOUT_PANDAS_OR_POLARS = "import sys; sys.modules.update(pandas=None, polars=None); "


def test_importing_combupy_needs_neither_pandas_nor_polars() -> None:
    imported = subprocess.run(
        [sys.executable, "-c", WITHOUT_PANDAS_OR_POLARS + "import combupy, combupy.timeseries"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert (imported.returncode, imported.stderr) == (0, "")


def test_writing_and_reading_rows_need_neither_pandas_nor_polars(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "pandas", None)
    monkeypatch.setitem(sys.modules, "polars", None)

    write_points("FPOWERGEN", as_rows(GENERATION_COLUMNS))

    assert query("FPOWERGEN").filter(
        power_plant="cl.site.t", fuel="diesel", scenario="avg"
    ).rows() == [point("cl.site.t", "diesel", at(1, 0), 3.5)]
