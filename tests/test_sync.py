"""Syncing a dataset: desired state, then plan, then execution, with every violation reported."""

from __future__ import annotations

import dataclasses
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest

from combupy.periods import Period
from combupy.registry import Registry
from combupy.sync import (
    AttributeVersion,
    Claim,
    Close,
    Dataset,
    Delete,
    DesiredState,
    Edge,
    Insert,
    Plan,
    PriorityChange,
    RuleViolationError,
    Violation,
    sync,
    sync_all,
)
from tests.testproject.models import AdminArea, Country, GeoAdmin, Province, Region, Site

pytestmark = pytest.mark.usefixtures("registry")

SAMPLE = Dataset("test.sample", kind="curated", timezone="America/Santiago")
OTHER = Dataset("test.other", kind="source", priority=100)
SEPTEMBER_6_2018_IN_CHILE = datetime(2018, 9, 6, 3, tzinfo=UTC)


def test_a_sync_plans_an_insert_per_new_claim_and_creates_their_entities() -> None:
    plan = sync(
        DesiredState(
            SAMPLE,
            claims=[
                Claim("cl", Country, "Chile"),
                Claim("cl.region.nuble", "region", "Ñuble", start="2018-09-06"),
            ],
        )
    )

    assert plan == Plan(
        dataset="test.sample",
        entries=(
            Insert(Claim("cl", "country", "Chile")),
            Insert(Claim("cl.region.nuble", "region", "Ñuble", SEPTEMBER_6_2018_IN_CHILE)),
        ),
        created=("cl", "cl.region.nuble"),
        executed=True,
    )


def test_syncing_the_same_desired_state_again_plans_nothing() -> None:
    desired = DesiredState(SAMPLE, claims=[Claim("cl", Country, "Chile")])
    sync(desired)

    plan = sync(desired)

    assert plan == Plan(dataset="test.sample", executed=True)


def test_moving_only_the_end_of_a_claim_plans_a_close() -> None:
    sync(DesiredState(SAMPLE, claims=[Claim("cl.province.nuble", Province, "Ñuble")]))

    plan = sync(
        DesiredState(
            SAMPLE, claims=[Claim("cl.province.nuble", Province, "Ñuble", end="2018-09-06")]
        )
    )

    assert plan.entries == (
        Close(Claim("cl.province.nuble", "province", "Ñuble"), end=SEPTEMBER_6_2018_IN_CHILE),
    )
    provinces = Province.objects.as_of("2018-01-01")
    assert [province.lifetime for province in provinces] == [
        Period(None, SEPTEMBER_6_2018_IN_CHILE)
    ]
    assert list(Province.objects.as_of("2019-01-01")) == []


def test_any_other_change_to_a_claim_plans_a_delete_and_an_insert() -> None:
    sync(DesiredState(SAMPLE, claims=[Claim("cl.region.nuble", Region, "Nuble")]))

    plan = sync(DesiredState(SAMPLE, claims=[Claim("cl.region.nuble", Region, "Ñuble")]))

    assert plan.entries == (
        Delete(Claim("cl.region.nuble", "region", "Nuble")),
        Insert(Claim("cl.region.nuble", "region", "Ñuble")),
    )
    assert [region.name for region in Region.objects.all()] == ["Ñuble"]


def test_a_claim_left_out_of_the_desired_state_is_deleted_and_its_entity_removed() -> None:
    chile, nuble = Claim("cl", Country, "Chile"), Claim("cl.region.nuble", Region, "Ñuble")
    sync(DesiredState(SAMPLE, claims=[chile, nuble]))

    plan = sync(DesiredState(SAMPLE, claims=[chile]))

    assert plan.entries == (Delete(Claim("cl.region.nuble", "region", "Ñuble")),)
    assert plan.removed == ("cl.region.nuble",)
    assert [area.key for area in AdminArea.objects.all()] == ["cl"]


def test_a_change_of_the_datasets_priority_appears_in_the_plan() -> None:
    desired = DesiredState(SAMPLE, claims=[Claim("cl", Country, "Chile")])
    sync(desired)

    plan = sync(dataclasses.replace(desired, dataset=dataclasses.replace(SAMPLE, priority=5)))

    assert plan == Plan(dataset="test.sample", priority_change=PriorityChange(0, 5), executed=True)


def test_with_no_delete_a_claim_left_out_of_the_desired_state_stays() -> None:
    chile, nuble = Claim("cl", Country, "Chile"), Claim("cl.region.nuble", Region, "Ñuble")
    sync(DesiredState(SAMPLE, claims=[chile, nuble]))

    plan = sync(DesiredState(SAMPLE, claims=[chile]), no_delete=True)

    assert plan == Plan(dataset="test.sample", executed=True)
    assert [area.key for area in AdminArea.objects.all()] == ["cl", "cl.region.nuble"]


def test_with_no_delete_a_changed_claim_still_changes() -> None:
    sync(DesiredState(SAMPLE, claims=[Claim("cl.region.nuble", Region, "Nuble")]))

    plan = sync(
        DesiredState(SAMPLE, claims=[Claim("cl.region.nuble", Region, "Ñuble")]), no_delete=True
    )

    assert plan.entries == (
        Delete(Claim("cl.region.nuble", "region", "Nuble")),
        Insert(Claim("cl.region.nuble", "region", "Ñuble")),
    )
    assert [region.name for region in Region.objects.all()] == ["Ñuble"]


SITE_S = Claim("cl.site.s", Site, "Site S", start="2010-01-01")
BUILDING = AttributeVersion("cl.site.s", Site, {"status": "building"}, "2010-01-01", "2015-01-01")
RUNNING = AttributeVersion("cl.site.s", Site, {"status": "running"}, "2015-01-01")
JANUARY_1_IN_CHILE = {year: datetime(year, 1, 1, 3, tzinfo=UTC) for year in (2010, 2012, 2015)}


def test_with_no_delete_a_version_left_out_of_a_fact_that_the_desired_state_states_stays() -> None:
    sync(DesiredState(SAMPLE, claims=[SITE_S], attributes=[BUILDING, RUNNING]))

    plan = sync(DesiredState(SAMPLE, claims=[SITE_S], attributes=[RUNNING]), no_delete=True)

    assert plan == Plan(dataset="test.sample", executed=True)
    assert Site.objects.as_of("2012-01-01").get(key="cl.site.s").status == "building"


def test_with_no_delete_a_version_that_overlaps_a_stated_version_still_goes() -> None:
    sync(DesiredState(SAMPLE, claims=[SITE_S], attributes=[BUILDING, RUNNING]))
    running_from_2012 = dataclasses.replace(RUNNING, start="2012-01-01")

    plan = sync(
        DesiredState(SAMPLE, claims=[SITE_S], attributes=[running_from_2012]), no_delete=True
    )

    january = JANUARY_1_IN_CHILE
    assert plan.entries == (
        Delete(
            AttributeVersion(
                "cl.site.s", "site", {"status": "building"}, january[2010], january[2015]
            )
        ),
        Delete(AttributeVersion("cl.site.s", "site", {"status": "running"}, january[2015])),
        Insert(AttributeVersion("cl.site.s", "site", {"status": "running"}, january[2012])),
    )
    assert Site.objects.as_of("2013-01-01").get(key="cl.site.s").status == "running"


def test_claiming_an_entity_as_an_abstract_type_is_a_violation_and_changes_nothing() -> None:
    desired = DesiredState(
        SAMPLE, claims=[Claim("cl", Country, "Chile"), Claim("cl.area.x", AdminArea, "X")]
    )

    with pytest.raises(RuleViolationError) as error:
        sync(desired)

    assert error.value.violations == [
        Violation(
            "test.sample",
            "cl.area.x: admin_area is an abstract type, so no entity can have it as its own type",
        )
    ]
    assert list(AdminArea.objects.all()) == []


def test_every_violation_of_a_sync_is_reported_together() -> None:
    desired = DesiredState(
        SAMPLE,
        claims=[
            Claim("cl.area.x", AdminArea, "X"),
            Claim("cl.planet.mars", "planet", "Mars"),
            Claim("cl.region.nuble", Region, "Ñuble", start="2018-09-31"),
            Claim("cl.region.biobio", Region, "Biobío", start="2018-01-01", end="2018-01-01"),
        ],
    )

    with pytest.raises(RuleViolationError) as error:
        sync(desired)

    assert [str(violation) for violation in error.value.violations] == [
        "test.sample: cl.region.nuble: '2018-09-31' is not a date or an ISO timestamp",
        "test.sample: cl.region.biobio: the period [2018-01-01T03:00:00+00:00,"
        " 2018-01-01T03:00:00+00:00) is empty: its start is not before its end",
        "test.sample: cl.planet.mars: there is no entity type planet",
        "test.sample: cl.area.x: admin_area is an abstract type, so no entity can have it as its"
        " own type",
    ]


def test_a_sync_that_breaks_a_rule_changes_nothing_at_all() -> None:
    desired = DesiredState(
        SAMPLE, claims=[Claim("cl", Country, "Chile"), Claim("cl.region.biobio", Region, "Biobío")]
    )
    sync(desired)

    with pytest.raises(RuleViolationError):
        sync(
            DesiredState(
                dataclasses.replace(SAMPLE, priority=5),
                claims=[
                    Claim("cl", Country, "República de Chile"),
                    Claim("cl.region.nuble", Region, "Ñuble"),
                    Claim("cl.area.x", AdminArea, "X"),
                ],
            )
        )

    assert sync(desired, dry_run=True) == Plan(dataset="test.sample")
    assert [(area.key, area.name) for area in AdminArea.objects.all()] == [
        ("cl", "Chile"),
        ("cl.region.biobio", "Biobío"),
    ]


def test_syncing_an_empty_desired_state_removes_the_datasets_claims() -> None:
    chile, nuble = Claim("cl", Country, "Chile"), Claim("cl.region.nuble", Region, "Ñuble")
    sync(DesiredState(SAMPLE, claims=[chile, nuble]))
    sync(DesiredState(Dataset("cl.curated", kind="curated"), claims=[chile]))

    plan = sync(DesiredState(SAMPLE))

    assert plan == Plan(
        dataset="test.sample",
        entries=(
            Delete(Claim("cl", "country", "Chile")),
            Delete(Claim("cl.region.nuble", "region", "Ñuble")),
        ),
        removed=("cl.region.nuble",),
        executed=True,
    )
    assert [area.key for area in AdminArea.objects.all()] == ["cl"]


def test_syncs_run_one_at_a_time() -> None:
    datasets = [Dataset(f"test.source{n}", kind="source") for n in range(8)]
    start = threading.Barrier(len(datasets))

    def claim_chile(dataset: Dataset) -> Plan:
        start.wait()
        return sync(DesiredState(dataset, claims=[Claim("cl", Country, "Chile")]))

    with ThreadPoolExecutor(len(datasets)) as pool:
        plans = list(pool.map(claim_chile, datasets))

    assert sorted(plan.created for plan in plans) == [()] * 7 + [("cl",)]
    assert [area.key for area in AdminArea.objects.all()] == ["cl"]


def test_a_dataset_needs_a_known_kind_and_time_zone_and_claims_a_key_once() -> None:
    dataset = Dataset("test.bad", kind="guessed", timezone="Mars/Olympus")  # type: ignore[arg-type]
    desired = DesiredState(
        dataset,
        claims=[Claim("cl", Country, "Chile", start="2000-01-01"), Claim("cl", Country, "Chile")],
    )

    with pytest.raises(RuleViolationError) as error:
        sync(desired)

    assert [str(violation) for violation in error.value.violations] == [
        "test.bad: the dataset's kind must be curated, source or derived, not 'guessed'",
        "test.bad: the dataset's time zone 'Mars/Olympus' is not a known time zone",
        "test.bad: cl is claimed twice",
    ]


def test_a_dry_run_returns_the_plan_with_its_violations_and_changes_nothing(
    registry: Registry,
) -> None:
    desired = DesiredState(
        SAMPLE, claims=[Claim("cl", Country, "Chile"), Claim("cl.area.x", AdminArea, "X")]
    )

    plan = sync(desired, dry_run=True)

    assert plan == Plan(
        dataset="test.sample",
        entries=(
            Insert(Claim("cl", "country", "Chile")),
            Insert(Claim("cl.area.x", "admin_area", "X")),
        ),
        created=("cl", "cl.area.x"),
        violations=(
            Violation(
                "test.sample",
                "cl.area.x: admin_area is an abstract type, so no entity can have it as its own"
                " type",
            ),
        ),
    )
    assert list(AdminArea.objects.all()) == []


def test_datasets_synced_together_may_reference_each_others_entities_in_any_order() -> None:
    other = DesiredState(
        OTHER,
        claims=[Claim("cl.region.nuble", Region, "Ñuble")],
        edges=[Edge(GeoAdmin, "cl.region.nuble", "cl")],
    )
    sample = DesiredState(SAMPLE, claims=[Claim("cl", Country, "Chile")])

    plans = sync_all([other, sample])

    assert [(plan.dataset, plan.created, plan.executed) for plan in plans] == [
        ("test.other", ("cl.region.nuble",), True),
        ("test.sample", ("cl",), True),
    ]
    assert [area.key for area in AdminArea.objects.all()] == ["cl", "cl.region.nuble"]


def test_a_broken_rule_in_any_dataset_synced_together_changes_none_of_them() -> None:
    sample = DesiredState(SAMPLE, claims=[Claim("cl", Country, "Chile")])
    other = DesiredState(OTHER, claims=[Claim("cl.area.x", AdminArea, "X")])
    abstract = Violation(
        "test.other",
        "cl.area.x: admin_area is an abstract type, so no entity can have it as its own type",
    )

    with pytest.raises(RuleViolationError) as error:
        sync_all([sample, other])

    assert error.value.violations == [abstract]
    assert list(AdminArea.objects.all()) == []
    plans = sync_all([sample, other], dry_run=True)
    assert [plan.violations for plan in plans] == [(abstract,), (abstract,)]


def test_two_desired_states_of_one_dataset_cant_sync_together() -> None:
    with pytest.raises(ValueError, match=r"more than one desired state of test\.sample$"):
        sync_all([DesiredState(SAMPLE), DesiredState(OTHER), DesiredState(SAMPLE)])
