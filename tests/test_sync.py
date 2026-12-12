"""Syncing a dataset: desired state, then plan, then execution, with every violation reported."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from combupy.registry import Registry
from combupy.sync import (
    Claim,
    Dataset,
    DesiredState,
    Insert,
    Plan,
    RuleViolationError,
    Violation,
    sync,
)
from tests.testproject.models import AdminArea, Country, Region

pytestmark = pytest.mark.usefixtures("registry")

SAMPLE = Dataset("test.sample", kind="curated", timezone="America/Santiago")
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
