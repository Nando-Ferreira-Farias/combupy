"""Series and entities: a write that would remove an entity that series use is refused, and the
entity goes once its series do.

The story is the generation ticker of `test_points`: hourly power generation by plant (sites of
the test project), fuel and scenario, in America/Santiago. Solar park P generates, so the series
of its points use it.
"""

from __future__ import annotations

import json

import pytest

from combupy.registry import Registry
from combupy.sync import (
    Claim,
    Dataset,
    DesiredState,
    RuleViolationError,
    Violation,
    Writer,
    sync,
    sync_all,
)
from combupy.timeseries import (
    EntityDimension,
    Ticker,
    create_ticker,
    delete_series,
    delete_ticker,
    get_ticker,
    query,
    write_points,
)
from tests.support import Folder, Project, run
from tests.test_points import (
    SAMPLE,
    at,
    plants,  # noqa: F401  (a fixture, used through usefixtures)
    point,
)
from tests.testproject.models import Machine, Site, SolarPark

SITE_S = Claim("cl.site.s", Site, "Site S")
SITE_T = Claim("cl.site.t", Site, "Site T", start="2018-01-01")
MACHINE_M1 = Claim("cl.machine.m1", Machine, "Site S machine 1")

SOLAR_PARK_P = Claim("cl.solar_park.p", SolarPark, "Solar park P")

WITHOUT_P = DesiredState(SAMPLE, claims=[SITE_S, SITE_T, MACHINE_M1])
"""test.sample's claims in the `plants` fixture, but for its claim of solar park P, which is P's
only claim: a sync of it removes P."""

P_GENERATES = point("cl.solar_park.p", "solar", at(1, 12), 50.0)

P_IN_SERIES = Violation(
    "test.sample", "cl.solar_park.p: it can't be removed while series of FPOWERGEN use it"
)


def p_generation() -> list[dict[str, object]]:
    """Solar park P's solar generation in the average scenario, read back."""
    return (
        query("FPOWERGEN")
        .filter(power_plant="cl.solar_park.p", fuel="solar", scenario="avg")
        .rows()
    )


@pytest.mark.usefixtures("plants")
def test_a_sync_that_would_remove_a_plant_with_series_is_refused_naming_its_ticker() -> None:
    write_points("FPOWERGEN", [P_GENERATES])

    with pytest.raises(RuleViolationError) as refused:
        sync(WITHOUT_P)

    assert refused.value.violations == [P_IN_SERIES]
    assert SolarPark.objects.get(key="cl.solar_park.p").name == "Solar park P"
    assert p_generation() == [P_GENERATES]


OTHER = Dataset("test.other", kind="source", priority=100)
"""A second source, which ranks after test.sample."""


@pytest.mark.usefixtures("plants")
def test_sync_all_refuses_it_once_per_entity_and_lists_it_in_a_dry_runs_plans() -> None:
    sync(DesiredState(OTHER, claims=[Claim("cl.solar_park.p", SolarPark, "P")]))
    write_points("FPOWERGEN", [P_GENERATES])
    both_drop_p = [WITHOUT_P, DesiredState(OTHER)]

    planned = sync_all(both_drop_p, dry_run=True)

    assert [plan.violations for plan in planned] == [(P_IN_SERIES,), (P_IN_SERIES,)]
    assert [plan.removed for plan in planned] == [("cl.solar_park.p",), ("cl.solar_park.p",)]
    with pytest.raises(RuleViolationError) as refused:
        sync_all(both_drop_p)
    assert refused.value.violations == [P_IN_SERIES]
    assert SolarPark.objects.get(key="cl.solar_park.p").name == "Solar park P"
    assert p_generation() == [P_GENERATES]


@pytest.mark.usefixtures("plants")
def test_a_sync_that_drops_a_claim_of_a_plant_with_series_but_not_the_last_is_carried_out() -> None:
    sync(DesiredState(OTHER, claims=[Claim("cl.solar_park.p", SolarPark, "P")]))
    write_points("FPOWERGEN", [P_GENERATES])

    plan = sync(WITHOUT_P)

    assert (plan.executed, plan.removed) == (True, ())
    assert SolarPark.objects.get(key="cl.solar_park.p").name == "P"


@pytest.mark.usefixtures("plants")
def test_retiring_a_plant_with_series_keeps_it_so_a_writer_carries_it_out() -> None:
    write_points("FPOWERGEN", [P_GENERATES])

    plan = Writer(SAMPLE).retire("cl.solar_park.p", "2025-01-01")

    assert (plan.executed, plan.removed) == (True, ())
    assert p_generation() == [P_GENERATES]


CAPACITY = Ticker(
    "FCAPACITY",
    "Available capacity",
    "float",
    "single",
    "capacity",
    dimensions=[EntityDimension("power_plant", Site)],
)
"""A second ticker of plants."""


@pytest.mark.usefixtures("plants")
def test_each_entity_is_one_violation_naming_every_ticker_whose_series_use_it() -> None:
    create_ticker(CAPACITY)
    write_points("FPOWERGEN", [P_GENERATES])
    write_points(
        "FCAPACITY",
        [
            {"power_plant": plant, "ref_ts": at(1, 0), "value": 100.0}
            for plant in ("cl.solar_park.p", "cl.site.t")
        ],
    )

    with pytest.raises(RuleViolationError) as refused:
        sync(DesiredState(SAMPLE, claims=[SITE_S, MACHINE_M1]))

    assert refused.value.violations == [
        Violation("test.sample", "cl.site.t: it can't be removed while series of FCAPACITY use it"),
        Violation(
            "test.sample",
            "cl.solar_park.p: it can't be removed while series of FCAPACITY and FPOWERGEN use it",
        ),
    ]


P_SERIES = {"power_plant": "cl.solar_park.p", "fuel": "solar"}


@pytest.mark.usefixtures("plants")
def test_once_its_series_are_deleted_the_same_sync_removes_the_plant() -> None:
    write_points("FPOWERGEN", [P_GENERATES, {**P_GENERATES, "scenario": "p90"}])
    delete_series("FPOWERGEN", {**P_SERIES, "scenario": "avg"})

    with pytest.raises(RuleViolationError) as refused:
        sync(WITHOUT_P)
    assert refused.value.violations == [P_IN_SERIES]

    delete_series("FPOWERGEN", {**P_SERIES, "scenario": "p90"})
    removed = sync(WITHOUT_P)

    assert removed.removed == ("cl.solar_park.p",)
    with pytest.raises(SolarPark.DoesNotExist):
        SolarPark.objects.get(key="cl.solar_park.p")


@pytest.mark.usefixtures("plants")
def test_once_the_ticker_of_its_series_is_deleted_the_same_sync_removes_the_plant() -> None:
    write_points("FPOWERGEN", [P_GENERATES])
    delete_ticker("FPOWERGEN", cascade=True)

    removed = sync(WITHOUT_P)

    assert removed.removed == ("cl.solar_park.p",)


def test_with_time_series_off_a_sync_removes_an_entity_as_before(registry: Registry) -> None:
    assert not registry.settings.TIMESERIES
    sync(DesiredState(SAMPLE, claims=[*WITHOUT_P.claims, SOLAR_PARK_P]))

    removed = sync(WITHOUT_P)

    assert removed.removed == ("cl.solar_park.p",)


@pytest.fixture
def plant_folder(timeseries: str, demo: Project, capsys: pytest.CaptureFixture[str]) -> Folder:
    """The demo project with time series on, and a dataset folder in its data folder that claims
    the plant cl.site.p, applied. The capacity ticker's series use the plant."""
    folder = Folder(demo.root / "data" / "test.plants")
    folder.write("_dataset.tsv", "field|value", "key|test.plants", "kind|curated")
    folder.write("entity/site.tsv", "key|name|exists_from|exists_to", "cl.site.p|Plant P||")
    assert run(["apply", "--execute"], capsys)[0] == 0
    create_ticker(CAPACITY)
    write_points("FCAPACITY", [{"power_plant": "cl.site.p", "ref_ts": at(1, 0), "value": 9.0}])
    return folder


PLANT_IN_SERIES = "cl.site.p: it can't be removed while series of FCAPACITY use it"


def test_apply_refuses_a_plan_that_removes_a_plant_with_series_with_the_violation(
    plant_folder: Folder, capsys: pytest.CaptureFixture[str]
) -> None:
    plant_folder.write("entity/site.tsv", "key|name|exists_from|exists_to")

    exit_code, out, err = run(["apply", "--execute", "--json"], capsys)

    assert (exit_code, err) == (1, "")
    shown = json.loads(out)
    assert shown["executed"] is False
    assert [plan["removed"] for plan in shown["plans"]] == [["cl.site.p"]]
    assert shown["violations"] == [{"dataset": "test.plants", "message": PLANT_IN_SERIES}]

    exit_code, out, err = run(["apply", "--execute"], capsys)

    assert exit_code == 1
    assert "  removes cl.site.p\n" in out
    assert err == (
        "combupy: error: the plan breaks a rule, so nothing has changed:\n"
        f"  test.plants: {PLANT_IN_SERIES}\n"
    )
    assert run(["show", "cl.site.p"], capsys)[0] == 0


def test_apply_refuses_it_even_when_the_ticker_files_delete_the_ticker_in_the_same_run(
    plant_folder: Folder, capsys: pytest.CaptureFixture[str]
) -> None:
    plant_folder.write("entity/site.tsv", "key|name|exists_from|exists_to")
    Folder(plant_folder.root.parent).write(
        "tickers.tsv", "code|name|description|unit|value_type|time_axis_mode|data_table"
    )

    exit_code, out, err = run(["apply", "--execute", "--json"], capsys)

    assert (exit_code, err) == (1, "")
    shown = json.loads(out)
    assert shown["executed"] is False
    assert [ticker["code"] for ticker in shown["tickers"]["deletes"]] == ["FCAPACITY"]
    assert shown["violations"] == [{"dataset": "test.plants", "message": PLANT_IN_SERIES}]
    assert get_ticker("FCAPACITY") == CAPACITY.normalized()
    assert run(["show", "cl.site.p"], capsys)[0] == 0
