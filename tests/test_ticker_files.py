"""The ticker files: a data curator declares the project's tickers in `tickers.tsv` and their
dimensions in `ticker_dimensions.tsv`, at the root of the data folder, checks them with
`validate`, and brings the time-series catalog in line with them with `apply`.

The story is the generation ticker of `test_points` (hourly power generation by plant, fuel and
scenario) and an hourly spot price, beside a dataset folder, test.plants, that claims the plants.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from combupy.cli import main
from combupy.timeseries import EntityDimension, Ticker, ValueDimension, tickers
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


def test_ticker_files_with_time_series_off_are_a_usage_error(
    offline: Folder, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COMBUPY_TIMESERIES", "false")
    write_plants(offline)
    offline.write("tickers.tsv", *TICKERS)

    exit_code, out, err = run(["validate"], capsys)

    assert (exit_code, out) == (2, "")
    assert err == (
        "combupy: error: data holds ticker files, but time series are off: turn TIMESERIES on"
        " (then run migrate), or remove them\n"
    )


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
