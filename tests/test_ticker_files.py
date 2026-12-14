"""The ticker files: a data curator declares the project's tickers in `tickers.tsv` and their
dimensions in `ticker_dimensions.tsv`, at the root of the data folder, checks them with
`validate`, and brings the project's tickers in line with them with `apply`.

The story is the generation ticker of `test_points` (hourly power generation by plant, fuel and
scenario) and an hourly spot price, beside a dataset folder, test.plants, that claims the plants.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from combupy.cli import main
from combupy.timeseries import (
    EntityDimension,
    Ticker,
    ValueDimension,
    get_ticker,
    query,
    tickers,
    write_points,
)
from tests.support import Folder, Project, run

TICKERS = (
    "code|name|description|unit|value_type|time_axis_mode|data_table",
    "FPOWERGEN|Power generation|Hourly generation by plant, fuel and scenario|MWh|float|single"
    "|generation",
    "SPOT|Spot price||USD/MWh|float|single|prices",
)
"""`tickers.tsv`: the generation ticker and the spot price."""

DIMENSIONS = (
    "ticker|name|kind|entity_type|default",
    "FPOWERGEN|power_plant|entity|site|",
    "FPOWERGEN|fuel|value||",
    "FPOWERGEN|scenario|value||",
)
"""`ticker_dimensions.tsv`: the generation ticker's dimensions. The spot price has none."""


def write_plants(data: Folder) -> None:
    """The dataset folder test.plants: sites S and T, and machine m1."""
    data.write("test.plants/_dataset.tsv", "field|value", "key|test.plants", "kind|curated")
    data.write(
        "test.plants/entity/site.tsv",
        "key|name|exists_from|exists_to",
        "cl.site.s|Site S||",
        "cl.site.t|Site T|2018-01-01|",
    )
    data.write(
        "test.plants/entity/machine.tsv", "key|name|exists_from|exists_to", "cl.machine.m1|M1||"
    )


@pytest.fixture
def offline(project: Project, monkeypatch: pytest.MonkeyPatch) -> Folder:
    """A project made by `startproject demo`, with the test project's catalog, time series on
    and no database, run from its directory. Returns its data folder."""
    assert main(["startproject", "demo"]) == 0
    monkeypatch.chdir(project.root / "demo")
    monkeypatch.setenv("COMBUPY_MODELS", "tests.testproject.models")
    monkeypatch.setenv("COMBUPY_TIMESERIES", "true")
    return Folder(Path("data"))


def test_validate_checks_the_ticker_files_beside_the_dataset_folders(
    offline: Folder, capsys: pytest.CaptureFixture[str]
) -> None:
    write_plants(offline)
    offline.write("tickers.tsv", *TICKERS)
    offline.write("ticker_dimensions.tsv", *DIMENSIONS)

    exit_code, out, err = run(["validate"], capsys)

    assert (exit_code, err) == (0, "")
    assert out.splitlines() == [
        "data/test.plants: 3 facts, 0 errors, 0 warnings",
        "data: 2 tickers, 0 errors, 0 warnings",
    ]


def test_a_data_folder_with_ticker_files_and_no_dataset_folder_validates(
    offline: Folder, capsys: pytest.CaptureFixture[str]
) -> None:
    offline.write("tickers.tsv", *TICKERS)

    exit_code, out, err = run(["validate"], capsys)

    assert (exit_code, err) == (0, "")
    assert out.splitlines() == ["data: 2 tickers, 0 errors, 0 warnings"]


def test_validate_reports_every_wrong_value_in_tickers_tsv(
    offline: Folder, capsys: pytest.CaptureFixture[str]
) -> None:
    offline.write(
        "tickers.tsv",
        *TICKERS,
        "FPOWERGEN|Power generation again||MWh|float|single|generation",
        "BAD CODE|Bad code||MWh|double|both|generation",
        "NONAME|||MWh|float|single|Prices",
        "RESERVED|Reserved||MWh|int|double|series",
    )

    exit_code, out, err = run(["validate"], capsys)

    assert (exit_code, err) == (1, "")
    assert out.splitlines() == [
        "data/tickers.tsv:4: code: the ticker FPOWERGEN appears more than once",
        "data/tickers.tsv:5: code: the code must be some text without spaces, not 'BAD CODE'",
        "data/tickers.tsv:5: value_type: the value type must be float, int, numeric, bool or"
        " text, not 'double'",
        "data/tickers.tsv:5: time_axis_mode: the time axis mode must be single or double, not"
        " 'both'",
        "data/tickers.tsv:6: name: a value is required",
        "data/tickers.tsv:6: data_table: the data table must be named in lower-case letters,"
        " digits and underscores, starting with a letter, in at most 63 characters, not 'Prices'",
        "data/tickers.tsv:7: data_table: the data table can't be named series: ticker,"
        " ticker_dimension, series, series_entity and alembic_version are taken",
        "data: 2 tickers, 7 errors, 0 warnings",
    ]


def test_validate_reports_every_wrong_value_in_ticker_dimensions_tsv(
    offline: Folder, capsys: pytest.CaptureFixture[str]
) -> None:
    offline.write("tickers.tsv", *TICKERS)
    offline.write(
        "ticker_dimensions.tsv",
        *DIMENSIONS,
        "FPOWERGEN|fuel|value||",
        "FPRICE|node|value||",
        "SPOT|node|entity||",
        "SPOT|zone|entity|bidding_zone|",
        "SPOT|scenario|value|site|",
        "SPOT|source|kind||",
        "SPOT|value|value||",
    )

    exit_code, out, err = run(["validate"], capsys)

    assert (exit_code, err) == (1, "")
    assert out.splitlines() == [
        "data/ticker_dimensions.tsv:5: name: FPOWERGEN has the dimension fuel more than once",
        "data/ticker_dimensions.tsv:6: ticker: there is no ticker FPRICE in tickers.tsv",
        "data/ticker_dimensions.tsv:7: entity_type: an entity dimension needs an entity type",
        "data/ticker_dimensions.tsv:8: entity_type: there is no entity type bidding_zone",
        "data/ticker_dimensions.tsv:9: entity_type: a value dimension has no entity type",
        "data/ticker_dimensions.tsv:10: kind: the kind must be entity or value, not 'kind'",
        "data/ticker_dimensions.tsv:11: name: the dimension value can't be named value:"
        " series_id, ref_ts, issue_ts and value are taken",
        "data: 2 tickers, 7 errors, 0 warnings",
    ]


def test_validate_reports_every_wrong_header_of_the_ticker_files(
    offline: Folder, capsys: pytest.CaptureFixture[str]
) -> None:
    offline.write(
        "tickers.tsv",
        "code|name|unit|value_type|data_table|frequency",
        "FPOWERGEN|Power generation|MWh|float|generation|hourly",
    )
    offline.write("ticker_dimensions.tsv", "ticker|name|entity_type", "FPOWERGEN|fuel|")

    exit_code, out, err = run(["validate"], capsys)

    assert (exit_code, err) == (1, "")
    assert out.splitlines() == [
        "data/tickers.tsv:1: frequency: unknown column; this file's columns are code, name,"
        " description, unit, value_type, time_axis_mode, data_table",
        "data/tickers.tsv:1: time_axis_mode: a required column is missing",
        "data/ticker_dimensions.tsv:1: kind: a required column is missing",
        "data: 0 tickers, 3 errors, 0 warnings",
    ]


def test_validate_checks_entity_defaults_against_the_dataset_folders_claims(
    offline: Folder, capsys: pytest.CaptureFixture[str]
) -> None:
    write_plants(offline)
    offline.write("tickers.tsv", *TICKERS)
    offline.write(
        "ticker_dimensions.tsv",
        "ticker|name|kind|entity_type|default",
        "FPOWERGEN|power_plant|entity|site|cl.site.s",
        "FPOWERGEN|fuel|value||diesel",
        "SPOT|plant|entity|facility|cl.site.t",
        "SPOT|site|entity|site|cl.machine.m1",
        "SPOT|park|entity|site|cl.site.elsewhere",
    )

    exit_code, out, err = run(["validate"], capsys)

    assert (exit_code, err) == (1, "")
    assert out.splitlines()[1:] == [
        "data/ticker_dimensions.tsv:5: default: cl.machine.m1 is a machine, not a site",
        "data/ticker_dimensions.tsv:6: default: warning: cl.site.elsewhere: no dataset folder"
        " claims it, so another dataset must claim it",
        "data: 2 tickers, 1 error, 1 warning",
    ]


@pytest.mark.parametrize("command", ["validate", "apply"])
def test_ticker_files_with_time_series_off_are_a_usage_error(
    offline: Folder,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    command: str,
) -> None:
    monkeypatch.setenv("COMBUPY_TIMESERIES", "false")
    write_plants(offline)
    offline.write("tickers.tsv", *TICKERS)

    exit_code, out, err = run([command], capsys)

    assert (exit_code, out) == (2, "")
    assert err == (
        "combupy: error: data holds ticker files, but time series are off: turn TIMESERIES on"
        " (then run migrate), or remove them\n"
    )


def test_a_data_folder_that_is_a_dataset_folder_may_hold_the_ticker_files(
    offline: Folder, capsys: pytest.CaptureFixture[str]
) -> None:
    offline.write("_dataset.tsv", "field|value", "key|test.plants", "kind|curated")
    offline.write("entity/site.tsv", "key|name|exists_from|exists_to", "cl.site.s|Site S||")
    offline.write("tickers.tsv", *TICKERS)
    offline.write("ticker_dimensions.tsv", *DIMENSIONS)

    exit_code, out, err = run(["validate"], capsys)

    assert (exit_code, err) == (0, "")
    assert out.splitlines() == [
        "data: 1 fact, 0 errors, 0 warnings",
        "data: 2 tickers, 0 errors, 0 warnings",
    ]


def test_validate_given_folders_leaves_the_ticker_files_out(
    offline: Folder, capsys: pytest.CaptureFixture[str]
) -> None:
    write_plants(offline)
    offline.write("tickers.tsv", "code|name", "BAD CODE|")

    exit_code, out, err = run(["validate", "data/test.plants"], capsys)

    assert (exit_code, err) == (0, "")
    assert out.splitlines() == ["data/test.plants: 3 facts, 0 errors, 0 warnings"]


GENERATION = Ticker(
    "FPOWERGEN",
    "Power generation",
    value_type="float",
    time_axis_mode="single",
    data_table="generation",
    dimensions=[
        EntityDimension("power_plant", "site"),
        ValueDimension("fuel"),
        ValueDimension("scenario"),
    ],
    description="Hourly generation by plant, fuel and scenario",
    unit="MWh",
)
"""The generation ticker, as `TICKERS` and `DIMENSIONS` declare it."""

SPOT = Ticker("SPOT", "Spot price", "float", "single", "prices", unit="USD/MWh")
"""The spot price, as `TICKERS` declares it."""

GENERATION_JSON = {
    "code": "FPOWERGEN",
    "name": "Power generation",
    "description": "Hourly generation by plant, fuel and scenario",
    "unit": "MWh",
    "value_type": "float",
    "time_axis_mode": "single",
    "data_table": "generation",
    "dimensions": [
        {"name": "power_plant", "kind": "entity", "entity_type": "site"},
        {"name": "fuel", "kind": "value", "entity_type": None},
        {"name": "scenario", "kind": "value", "entity_type": None},
    ],
}
"""The generation ticker, as `apply --json` shows it."""

SPOT_JSON = {
    "code": "SPOT",
    "name": "Spot price",
    "description": "",
    "unit": "USD/MWh",
    "value_type": "float",
    "time_axis_mode": "single",
    "data_table": "prices",
    "dimensions": [],
}
"""The spot price, as `apply --json` shows it."""

NOTHING: dict[str, list[Any]] = {
    "creates": [],
    "updates": [],
    "added_dimensions": [],
    "deletes": [],
}
"""A ticker plan that changes nothing, as `apply --json` shows it."""


@pytest.fixture
def data(timeseries: str, demo: Project) -> Folder:
    """A project made by `startproject demo` on the test project's registry, with time series on,
    run from its directory. Returns its data folder, which holds test.plants."""
    folder = Folder(demo.root / "data")
    write_plants(folder)
    return folder


def apply_json(argv: list[str], capsys: pytest.CaptureFixture[str]) -> Any:
    exit_code, out, err = run(["apply", *argv, "--json"], capsys)
    assert (exit_code, err) == (0, "")
    return json.loads(out)


def test_apply_plans_creating_the_tickers_and_execute_creates_them(
    data: Folder, capsys: pytest.CaptureFixture[str]
) -> None:
    data.write("tickers.tsv", *TICKERS)
    data.write("ticker_dimensions.tsv", *DIMENSIONS)

    shown = apply_json([], capsys)

    assert shown["executed"] is False
    assert shown["tickers"] == NOTHING | {"creates": [GENERATION_JSON, SPOT_JSON]}
    assert shown["violations"] == []
    assert tickers() == []

    executed = apply_json(["--execute"], capsys)

    assert executed["executed"] is True
    assert executed["tickers"] == shown["tickers"]
    assert tickers() == [GENERATION, SPOT]

    again = apply_json([], capsys)

    assert again["tickers"] == NOTHING


def generation_point(plant: str, fuel: str, hour: int, value: float) -> dict[str, object]:
    """A point of the generation ticker, on 2026-01-01 in Santiago."""
    ref_ts = f"2026-01-01T{hour:02}:00"
    return {"power_plant": plant, "fuel": fuel, "scenario": "avg", "ref_ts": ref_ts, "value": value}


@pytest.fixture
def loaded(data: Folder, capsys: pytest.CaptureFixture[str]) -> Folder:
    """The ticker files applied, then points written: the generation ticker's two series hold
    three points, and the spot price's one series two. Returns the data folder."""
    data.write("tickers.tsv", *TICKERS)
    data.write("ticker_dimensions.tsv", *DIMENSIONS)
    apply_json(["--execute"], capsys)
    write_points(
        "FPOWERGEN",
        [
            generation_point("cl.site.s", "diesel", 0, 9.5),
            generation_point("cl.site.s", "diesel", 1, 9.0),
            generation_point("cl.site.t", "coal", 0, 120.0),
        ],
    )
    write_points("SPOT", [{"ref_ts": f"2026-01-01T0{hour}:00", "value": 80.0} for hour in (0, 1)])
    return data


def test_apply_updates_labels_adds_a_dimension_with_its_default_and_deletes_a_ticker(
    loaded: Folder, capsys: pytest.CaptureFixture[str]
) -> None:
    loaded.write(
        "tickers.tsv",
        "code|name|description|unit|value_type|time_axis_mode|data_table",
        "FPOWERGEN|Gross generation|Hourly generation by plant, fuel and scenario|GWh|float"
        "|single|generation",
    )
    loaded.write("ticker_dimensions.tsv", *DIMENSIONS, "FPOWERGEN|source|value||cen")

    shown = apply_json([], capsys)

    assert shown["tickers"] == {
        "creates": [],
        "updates": [
            {
                "code": "FPOWERGEN",
                "changes": {
                    "name": {"old": "Power generation", "new": "Gross generation"},
                    "unit": {"old": "MWh", "new": "GWh"},
                },
            }
        ],
        "added_dimensions": [
            {
                "ticker": "FPOWERGEN",
                "name": "source",
                "kind": "value",
                "entity_type": None,
                "default": "cen",
            }
        ],
        "deletes": [SPOT_JSON | {"series": 1, "points": 2}],
    }

    kept = apply_json(["--execute", "--no-delete"], capsys)

    assert kept["tickers"] == shown["tickers"] | {"deletes": []}
    assert [ticker.code for ticker in tickers()] == ["FPOWERGEN", "SPOT"]
    generation = get_ticker("FPOWERGEN")
    assert (generation.name, generation.unit) == ("Gross generation", "GWh")
    assert generation.dimensions[-1] == ValueDimension("source")
    assert [
        (row["power_plant"], row["fuel"], row["source"], row["value"])
        for row in query("FPOWERGEN")
        .keep("power_plant", "fuel", "source")
        .filter(scenario="avg")
        .rows()
    ] == [
        ("cl.site.s", "diesel", "cen", 9.5),
        ("cl.site.s", "diesel", "cen", 9.0),
        ("cl.site.t", "coal", "cen", 120.0),
    ]

    deleted = apply_json(["--execute"], capsys)

    assert deleted["tickers"] == NOTHING | {"deletes": [SPOT_JSON | {"series": 1, "points": 2}]}
    assert [ticker.code for ticker in tickers()] == ["FPOWERGEN"]


def test_apply_prints_the_ticker_plan_after_the_datasets_plans(
    loaded: Folder, capsys: pytest.CaptureFixture[str]
) -> None:
    loaded.write(
        "tickers.tsv",
        "code|name|description|unit|value_type|time_axis_mode|data_table",
        "FPOWERGEN|Gross generation|Hourly generation by plant, fuel and scenario|GWh|float"
        "|single|generation",
        "FORECAST|Generation forecast||MWh|float|double|forecasts",
    )
    loaded.write(
        "ticker_dimensions.tsv",
        *DIMENSIONS,
        "FPOWERGEN|source|value||cen",
        "FORECAST|power_plant|entity|site|",
        "FORECAST|scenario|value||",
    )

    exit_code, out, err = run(["apply"], capsys)

    assert (exit_code, err) == (0, "")
    assert out.splitlines() == [
        "test.plants: nothing to change",
        "tickers: 1 create, 1 update, 1 dimension added, 1 delete",
        "  + FORECAST  Generation forecast (MWh): float points on a double axis in forecasts, by"
        " power_plant (site) and scenario",
        '  ~ FPOWERGEN  name: "Power generation" → "Gross generation", unit: MWh → GWh',
        "  + FPOWERGEN  dimension source, default cen",
        "  - SPOT  Spot price (USD/MWh), with 1 series and 2 points",
        "",
        "Nothing has changed: run apply with --execute to carry out the plan.",
    ]


def test_changes_the_tickers_with_series_refuse_are_reported_together_and_change_nothing(
    loaded: Folder, capsys: pytest.CaptureFixture[str]
) -> None:
    loaded.write(
        "tickers.tsv",
        "code|name|description|unit|value_type|time_axis_mode|data_table",
        "FPOWERGEN|Power generation||GWh|int|single|generation_int",
        "SPOT|Spot price||USD/MWh|float|double|forecasts",
    )
    loaded.write(
        "ticker_dimensions.tsv",
        "ticker|name|kind|entity_type|default",
        "FPOWERGEN|power_plant|entity|site|",
        "FPOWERGEN|scenario|value||",
        "FPOWERGEN|source|value||",
    )
    loaded.write(
        "test.plants/entity/solar_park.tsv",
        "key|name|exists_from|exists_to",
        "cl.solar_park.p|Solar park P||",
    )

    exit_code, out, err = run(["apply", "--execute", "--json"], capsys)

    assert (exit_code, err) == (1, "")
    shown = json.loads(out)
    assert shown["executed"] is False
    assert shown["plans"][0]["created"] == ["cl.solar_park.p"]
    assert [entry["code"] for entry in shown["tickers"]["updates"]] == ["FPOWERGEN", "SPOT"]
    assert shown["violations"] == [
        {
            "ticker": "FPOWERGEN",
            "message": "the ticker has series, so its value type can't change from float to int",
        },
        {
            "ticker": "FPOWERGEN",
            "message": "the ticker has series, so its data table can't change from generation to"
            " generation_int",
        },
        {"ticker": "FPOWERGEN", "message": "the dimension fuel can't be removed"},
        {
            "ticker": "FPOWERGEN",
            "message": "the ticker has series, so the new dimension source needs a default",
        },
        {
            "ticker": "SPOT",
            "message": "the ticker has series, so its time axis mode can't change from single to"
            " double",
        },
        {
            "ticker": "SPOT",
            "message": "the ticker has series, so its data table can't change from prices to"
            " forecasts",
        },
    ]
    assert tickers() == [GENERATION, SPOT]
    exit_code, _, _ = run(["show", "cl.solar_park.p"], capsys)
    assert exit_code != 0


@pytest.mark.parametrize(
    ("dimensions", "violation"),
    [
        (
            ["power_plant|entity|site", "scenario|value|"],
            "the dimension fuel can't be removed",
        ),
        (
            ["power_plant|entity|site", "fuel_type|value|", "scenario|value|"],
            "the dimension fuel can't be renamed fuel_type",
        ),
        (
            ["power_plant|entity|site", "scenario|value|", "fuel|value|"],
            "the dimensions can't be reordered: they are power_plant, fuel and scenario",
        ),
    ],
)
def test_a_dimension_removed_renamed_or_reordered_is_refused_as_apply_prints_it(
    loaded: Folder, capsys: pytest.CaptureFixture[str], dimensions: list[str], violation: str
) -> None:
    loaded.write(
        "ticker_dimensions.tsv",
        "ticker|name|kind|entity_type|default",
        *(f"FPOWERGEN|{dimension}|" for dimension in dimensions),
    )

    exit_code, out, err = run(["apply", "--execute"], capsys)

    assert exit_code == 1
    assert out.endswith("tickers: nothing to change\n")
    assert err == (
        "combupy: error: the plan breaks a rule, so nothing has changed:\n"
        f"  FPOWERGEN: {violation}\n"
    )
    assert tickers() == [GENERATION, SPOT]


def test_an_entity_default_may_name_a_key_that_a_dataset_claims_in_the_same_run(
    loaded: Folder, capsys: pytest.CaptureFixture[str]
) -> None:
    loaded.write(
        "test.plants/entity/site.tsv",
        "key|name|exists_from|exists_to",
        "cl.site.s|Site S||",
        "cl.site.t|Site T|2018-01-01|",
        "cl.site.n|Site N|2026-01-01|",
    )
    loaded.write("ticker_dimensions.tsv", *DIMENSIONS, "SPOT|power_plant|entity|site|cl.site.n")

    shown = apply_json([], capsys)

    assert shown["plans"][0]["created"] == ["cl.site.n"]
    assert shown["tickers"] == NOTHING | {
        "added_dimensions": [
            {
                "ticker": "SPOT",
                "name": "power_plant",
                "kind": "entity",
                "entity_type": "site",
                "default": "cl.site.n",
            }
        ]
    }
    assert shown["violations"] == []

    executed = apply_json(["--execute"], capsys)

    assert executed["executed"] is True
    assert executed["tickers"] == shown["tickers"]
    assert [
        (row["power_plant"], row["value"]) for row in query("SPOT").keep("power_plant").rows()
    ] == [("cl.site.n", 80.0), ("cl.site.n", 80.0)]


@pytest.mark.parametrize(
    ("default", "violation"),
    [
        ("cl.site.gone", "power_plant: there is no entity cl.site.gone"),
        ("cl.machine.m1", "power_plant: cl.machine.m1 is a machine, not a site"),
    ],
)
def test_an_entity_default_that_is_no_entity_of_the_dimensions_type_is_refused(
    loaded: Folder, capsys: pytest.CaptureFixture[str], default: str, violation: str
) -> None:
    loaded.write("ticker_dimensions.tsv", *DIMENSIONS, f"SPOT|power_plant|entity|site|{default}")

    exit_code, out, err = run(["apply", "--execute", "--json"], capsys)

    assert (exit_code, err) == (1, "")
    assert json.loads(out)["violations"] == [{"ticker": "SPOT", "message": violation}]
    assert get_ticker("SPOT") == SPOT


def test_every_entity_default_is_checked_as_validate_checks_it_even_one_apply_does_not_use(
    loaded: Folder, capsys: pytest.CaptureFixture[str]
) -> None:
    """A default of a dimension the ticker already has, or of a ticker that apply creates, sets no
    value, but is wrong all the same."""
    loaded.write("tickers.tsv", *TICKERS, "FSITE|Site output||MWh|float|single|generation")
    loaded.write(
        "ticker_dimensions.tsv",
        "ticker|name|kind|entity_type|default",
        "FPOWERGEN|power_plant|entity|site|cl.machine.m1",
        "FPOWERGEN|fuel|value||",
        "FPOWERGEN|scenario|value||",
        "FSITE|site|entity|site|cl.site.elsewhere",
    )

    exit_code, out, err = run(["apply", "--execute", "--json"], capsys)

    assert (exit_code, err) == (1, "")
    assert json.loads(out)["violations"] == [
        {"ticker": "FPOWERGEN", "message": "power_plant: cl.machine.m1 is a machine, not a site"},
        {"ticker": "FSITE", "message": "site: there is no entity cl.site.elsewhere"},
    ]
    assert [ticker.code for ticker in tickers()] == ["FPOWERGEN", "SPOT"]


def test_a_data_folder_with_only_ticker_files_applies(
    timeseries: str, demo: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    data = Folder(demo.root / "data")
    data.write("tickers.tsv", *TICKERS)
    data.write("ticker_dimensions.tsv", *DIMENSIONS)

    executed = apply_json(["--execute"], capsys)

    assert executed["plans"] == []
    assert executed["tickers"] == NOTHING | {"creates": [GENERATION_JSON, SPOT_JSON]}
    assert executed["executed"] is True
    assert tickers() == [GENERATION, SPOT]


def test_apply_given_folders_leaves_the_tickers_alone(
    loaded: Folder, capsys: pytest.CaptureFixture[str]
) -> None:
    loaded.write("tickers.tsv", *TICKERS[:2])

    executed = apply_json(["data/test.plants", "--execute"], capsys)

    assert executed["tickers"] is None
    assert [ticker.code for ticker in tickers()] == ["FPOWERGEN", "SPOT"]
    exit_code, out, _ = run(["apply", "data/test.plants"], capsys)
    assert (exit_code, "tickers" in out) == (0, False)


def test_ticker_files_with_a_problem_refuse_the_whole_apply(
    data: Folder, capsys: pytest.CaptureFixture[str]
) -> None:
    data.write("tickers.tsv", *TICKERS, "FPRICE|Price||USD/MWh|decimal|single|prices")

    exit_code, out, err = run(["apply", "--execute"], capsys)

    assert (exit_code, out) == (1, "")
    assert err == (
        "combupy: error: the ticker files have a problem, so nothing has changed:\n"
        "  data/tickers.tsv:4: value_type: the value type must be float, int, numeric, bool or"
        " text, not 'decimal'\n"
    )
    assert tickers() == []
    exit_code, _, _ = run(["show", "cl.site.s"], capsys)
    assert exit_code != 0


def test_a_ticker_with_no_series_yet_takes_new_frozen_fields_in_a_data_table_of_their_kind(
    data: Folder, capsys: pytest.CaptureFixture[str]
) -> None:
    data.write("tickers.tsv", *TICKERS)
    data.write("ticker_dimensions.tsv", *DIMENSIONS)
    apply_json(["--execute"], capsys)
    data.write(
        "tickers.tsv",
        *TICKERS[:2],
        "SPOT|Spot price||USD/MWh|numeric|double|price_forecasts",
        "FCAPACITY|Available capacity||MW|numeric|double|price_forecasts",
        "FPRICE|Marginal price||USD/MWh|int|single|generation",
    )

    exit_code, out, err = run(["apply", "--execute", "--json"], capsys)

    assert (exit_code, err) == (1, "")
    shown = json.loads(out)
    assert shown["tickers"]["updates"] == [
        {
            "code": "SPOT",
            "changes": {
                "value_type": {"old": "float", "new": "numeric"},
                "time_axis_mode": {"old": "single", "new": "double"},
                "data_table": {"old": "prices", "new": "price_forecasts"},
            },
        }
    ]
    assert shown["violations"] == [
        {
            "ticker": "FPRICE",
            "message": "the data table generation holds float points, not int points",
        }
    ]

    data.write(
        "tickers.tsv", *TICKERS[:2], "SPOT|Spot price||USD/MWh|numeric|double|price_forecasts"
    )
    apply_json(["--execute"], capsys)

    assert get_ticker("SPOT") == Ticker(
        "SPOT", "Spot price", "numeric", "double", "price_forecasts", unit="USD/MWh"
    )
