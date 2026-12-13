"""Versioned writes: a script changes a dataset fact by fact, and each write plans and checks as
a sync of the whole dataset would.

The story is site S and its machine m1 in test.sample. Site S's capacity grows to 145 MW on
2024-03-01, m1 retires on 2024-01-01, and so on. Plain dates are local days in America/Santiago.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from combupy.sync import (
    AttributeVersion,
    Claim,
    Close,
    Dataset,
    Delete,
    DesiredState,
    Insert,
    Plan,
    Writer,
    sync,
)
from tests.testproject.models import Site

pytestmark = pytest.mark.usefixtures("registry")

SAMPLE = Dataset("test.sample", kind="curated", timezone="America/Santiago")

SITE_S = Claim("cl.site.s", Site, "Site S", start="2015-03-01")

MARCH_1_2015_IN_CHILE = datetime(2015, 3, 1, 3, tzinfo=UTC)
JANUARY_1_2016_IN_CHILE = datetime(2016, 1, 1, 3, tzinfo=UTC)
JULY_1_2020_IN_CHILE = datetime(2020, 7, 1, 4, tzinfo=UTC)
MARCH_1_2024_IN_CHILE = datetime(2024, 3, 1, 3, tzinfo=UTC)


def site_s(
    capacity_mw: int,
    start: str | datetime | None = None,
    end: str | datetime | None = None,
    status: str = "operating",
) -> AttributeVersion:
    """A version of site S's site attributes, as a desired state or a plan holds it."""
    attributes = {"capacity_mw": Decimal(capacity_mw), "status": status}
    return AttributeVersion("cl.site.s", "site", attributes, start, end)


def site_s_from_2020() -> DesiredState:
    """Site S at 100 MW, then at 130 MW from 2020-07-01."""
    return DesiredState(
        SAMPLE,
        claims=[SITE_S],
        attributes=[site_s(100, "2015-03-01", "2020-07-01"), site_s(130, "2020-07-01")],
    )


def same_as_sync(write: Callable[[], Plan], equivalent: DesiredState) -> Plan:
    """The plan of `write`, once checked to be the plan of a sync of `equivalent`, and to leave
    the dataset's facts as that sync would: a sync of `equivalent` afterwards plans nothing."""
    expected = sync(equivalent, dry_run=True)
    plan = write()
    assert plan == dataclasses.replace(expected, executed=True)
    assert sync(equivalent, dry_run=True) == Plan(equivalent.dataset.key)
    return plan


def test_claiming_an_entity_plans_what_a_sync_of_the_claim_would() -> None:
    claim = Claim("cl.site.s", Site, "Site S", start="2015-03-01")
    expected = sync(DesiredState(SAMPLE, claims=[claim]), dry_run=True)

    plan = Writer(SAMPLE).claim("cl.site.s", Site, "Site S", start="2015-03-01")

    assert plan == Plan(
        dataset="test.sample",
        entries=(Insert(Claim("cl.site.s", "site", "Site S", MARCH_1_2015_IN_CHILE)),),
        created=("cl.site.s",),
        executed=True,
    )
    assert plan.entries == expected.entries
    assert [site.key for site in Site.objects.all()] == ["cl.site.s"]


def test_setting_attributes_from_an_instant_closes_the_version_in_force_and_opens_a_new_one() -> (
    None
):
    sync(site_s_from_2020())
    equivalent = DesiredState(
        SAMPLE,
        claims=[SITE_S],
        attributes=[
            site_s(100, "2015-03-01", "2020-07-01"),
            site_s(130, "2020-07-01", "2024-03-01"),
            site_s(145, "2024-03-01"),
        ],
    )

    plan = same_as_sync(
        lambda: Writer(SAMPLE).set("cl.site.s", "2024-03-01", capacity_mw=145), equivalent
    )

    assert plan.entries == (
        Close(site_s(130, JULY_1_2020_IN_CHILE), end=MARCH_1_2024_IN_CHILE),
        Insert(site_s(145, MARCH_1_2024_IN_CHILE)),
    )
    [site] = Site.objects.as_of("2025-01-01")
    assert (site.capacity_mw, site.status) == (Decimal(145), "operating")


def test_setting_attributes_from_the_start_of_a_version_changes_that_version() -> None:
    sync(site_s_from_2020())
    equivalent = DesiredState(
        SAMPLE,
        claims=[SITE_S],
        attributes=[site_s(100, "2015-03-01", "2020-07-01"), site_s(145, "2020-07-01")],
    )

    plan = same_as_sync(
        lambda: Writer(SAMPLE).set("cl.site.s", "2020-07-01", capacity_mw=145), equivalent
    )

    assert plan.entries == (
        Delete(site_s(130, JULY_1_2020_IN_CHILE)),
        Insert(site_s(145, JULY_1_2020_IN_CHILE)),
    )


def test_setting_attributes_where_no_version_is_in_force_opens_one_until_the_next() -> None:
    sync(DesiredState(SAMPLE, claims=[SITE_S], attributes=[site_s(130, "2020-07-01")]))
    equivalent = DesiredState(
        SAMPLE,
        claims=[SITE_S],
        attributes=[
            site_s(90, "2016-01-01", "2020-07-01", status="building"),
            site_s(130, "2020-07-01"),
        ],
    )

    plan = same_as_sync(
        lambda: Writer(SAMPLE).set("cl.site.s", "2016-01-01", capacity_mw=90, status="building"),
        equivalent,
    )

    assert plan.entries == (
        Insert(site_s(90, JANUARY_1_2016_IN_CHILE, JULY_1_2020_IN_CHILE, status="building")),
    )


def test_setting_the_values_an_entity_already_has_changes_nothing() -> None:
    sync(site_s_from_2020())

    plan = Writer(SAMPLE).set("cl.site.s", "2024-03-01", capacity_mw="130", status="operating")

    assert plan == Plan("test.sample", executed=True)
