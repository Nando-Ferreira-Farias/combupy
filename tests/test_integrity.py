"""Integrity across datasets: a sync can't leave another dataset's facts dangling.

test.sample (priority 0) claims the commune of Chillán and site S. test.other (priority 100)
claims nothing of its own there but states facts about them: it places site S in Chillán and gives
the site attributes. Every sync re-resolves the entities' lifetimes and checks every dataset's
facts against them, so a sync of test.sample that drops or shortens a claim those facts rely on is
refused, names both datasets, and changes nothing. Plain dates are local days in
America/Santiago.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from combupy.periods import Period
from combupy.sync import (
    Alias,
    AttributeVersion,
    Claim,
    Dataset,
    DesiredState,
    Edge,
    RelationVersion,
    RuleViolationError,
    Violation,
    Writer,
    sync,
)
from tests.testproject.models import Commune, GeoAdmin, Machine, Site, Supply

pytestmark = pytest.mark.usefixtures("registry")

SAMPLE = Dataset("test.sample", kind="curated", timezone="America/Santiago")
OTHER = Dataset("test.other", kind="source", priority=100, timezone="America/Santiago")

CHILLAN = Claim("cl.commune.chillan", Commune, "Chillán")
SITE_S = Claim("cl.site.s", Site, "Site S", start="2015-03-01")

MARCH_1_2015_IN_CHILE = datetime(2015, 3, 1, 3, tzinfo=UTC)


def test_dropping_the_last_claim_of_an_entity_another_datasets_edge_names_is_refused() -> None:
    sync(DesiredState(SAMPLE, claims=[CHILLAN, SITE_S]))
    sync(
        DesiredState(
            OTHER, edges=[Edge(GeoAdmin, "cl.site.s", "cl.commune.chillan", start="2015-03-01")]
        )
    )

    with pytest.raises(RuleViolationError) as error:
        sync(DesiredState(SAMPLE, claims=[SITE_S]))

    assert error.value.violations == [
        Violation(
            "test.other",
            "cl.site.s: no dataset claims cl.commune.chillan, so it can't be its parent in"
            " geo_admin, now that test.sample no longer claims cl.commune.chillan",
        )
    ]
    assert [commune.key for commune in Commune.objects.all()] == ["cl.commune.chillan"]


def test_shortening_a_claim_under_another_datasets_attribute_version_is_refused() -> None:
    sync(DesiredState(SAMPLE, claims=[SITE_S]))
    sync(DesiredState(OTHER, attributes=[site_s(95, "2015-03-01")]))

    with pytest.raises(RuleViolationError) as error:
        sync(DesiredState(SAMPLE, claims=[dataclasses.replace(SITE_S, start="2016-01-01")]))

    assert error.value.violations == [
        Violation(
            "test.other",
            "cl.site.s: its site version in [2015-03-01T03:00:00+00:00, ∞) lies outside its"
            " lifetime [2016-01-01T03:00:00+00:00, ∞), now that test.sample changes its claim of"
            " cl.site.s",
        )
    ]
    [site] = Site.objects.as_of("2015-06-01")
    assert (site.lifetime, site.capacity_mw) == (Period(MARCH_1_2015_IN_CHILE, None), Decimal(95))


def test_every_rule_a_desired_state_breaks_is_reported_at_once_and_nothing_changes() -> None:
    sync(DesiredState(SAMPLE, claims=[CHILLAN, SITE_S]))
    sync(
        DesiredState(
            OTHER,
            attributes=[site_s(95, "2015-03-01")],
            edges=[Edge(GeoAdmin, "cl.site.s", "cl.commune.chillan", start="2017-01-01")],
            aliases=[Alias("cl.site.s", "cl.cen", "PFV-S", start="2017-01-01")],
        )
    )
    shortened_s = dataclasses.replace(SITE_S, start="2016-01-01")

    with pytest.raises(RuleViolationError) as error:
        sync(
            DesiredState(
                SAMPLE,
                claims=[shortened_s],
                aliases=[Alias("cl.site.s", "cl.cen", "PFV-S", start="2016-01-01")],
            )
        )

    assert [str(violation) for violation in error.value.violations] == [
        "test.other: cl.site.s: no dataset claims cl.commune.chillan, so it can't be its parent in"
        " geo_admin, now that test.sample no longer claims cl.commune.chillan",
        "test.sample: cl.site.s: cl.cen PFV-S can't be its alias in [2016-01-01T03:00:00+00:00,"
        " ∞): test.other already gives cl.cen PFV-S to cl.site.s in"
        " [2017-01-01T03:00:00+00:00, ∞)",
        "test.other: cl.site.s: its site version in [2015-03-01T03:00:00+00:00, ∞) lies outside"
        " its lifetime [2016-01-01T03:00:00+00:00, ∞), now that test.sample changes its claim of"
        " cl.site.s",
    ]
    assert [commune.key for commune in Commune.objects.all()] == ["cl.commune.chillan"]
    assert [site.lifetime for site in Site.objects.all()] == [Period(MARCH_1_2015_IN_CHILE, None)]
    assert Site.objects.as_of("2016-06-01").by_alias("cl.cen", "PFV-S") is None


def test_removing_a_dataset_whose_entities_other_datasets_facts_name_is_refused() -> None:
    sync(DesiredState(SAMPLE, claims=[CHILLAN, SITE_S]))
    sync(
        DesiredState(
            OTHER,
            attributes=[site_s(95, "2015-03-01")],
            edges=[Edge(GeoAdmin, "cl.site.s", "cl.commune.chillan", start="2015-03-01")],
            aliases=[Alias("cl.site.s", "cl.cen", "PFV-S", start="2015-03-01")],
        )
    )

    with pytest.raises(RuleViolationError) as error:
        sync(DesiredState(SAMPLE))

    assert [str(violation) for violation in error.value.violations] == [
        "test.other: cl.site.s: no dataset claims it, so it can't have an edge in geo_admin, now"
        " that test.sample no longer claims cl.site.s",
        "test.other: cl.site.s: no dataset claims cl.commune.chillan, so it can't be its parent in"
        " geo_admin, now that test.sample no longer claims cl.commune.chillan",
        "test.other: cl.site.s: no dataset claims it, so it can't have the alias cl.cen PFV-S, now"
        " that test.sample no longer claims cl.site.s",
        "test.other: cl.site.s: no dataset claims it, so it can't have site attributes, now that"
        " test.sample no longer claims cl.site.s",
    ]
    assert [site.key for site in Site.objects.all()] == ["cl.site.s"]


def test_shortening_a_claim_is_refused_for_every_fact_of_another_dataset_left_outside() -> None:
    m1 = Claim("cl.machine.m1", Machine, "Machine 1", start="2015-03-01")
    sync(DesiredState(SAMPLE, claims=[CHILLAN, SITE_S]))
    sync(
        DesiredState(
            OTHER,
            claims=[m1],
            attributes=[
                AttributeVersion(
                    m1.key, Machine, {"status": "operating", "backs_up": "cl.site.s"}, "2015-03-01"
                )
            ],
            edges=[Edge(GeoAdmin, "cl.site.s", "cl.commune.chillan", start="2015-03-01")],
            aliases=[Alias("cl.site.s", "cl.cen", "PFV-S", start="2015-03-01")],
            relations=[
                RelationVersion(
                    Supply, {"machine": m1.key, "site": "cl.site.s"}, {"share": 1}, "2015-03-01"
                )
            ],
        )
    )
    shortened_s = dataclasses.replace(SITE_S, start="2016-01-01")

    with pytest.raises(RuleViolationError) as error:
        sync(DesiredState(SAMPLE, claims=[CHILLAN, shortened_s]))

    from_2015, from_2016 = "[2015-03-01T03:00:00+00:00, ∞)", "[2016-01-01T03:00:00+00:00, ∞)"
    now_that = "now that test.sample changes its claim of cl.site.s"
    assert [str(violation) for violation in error.value.violations] == [
        f"test.other: cl.site.s: its edge in geo_admin in {from_2015} lies outside its lifetime"
        f" {from_2016}, {now_that}",
        f"test.other: cl.site.s: its alias cl.cen PFV-S in {from_2015} lies outside its lifetime"
        f" {from_2016}, {now_that}",
        f"test.other: cl.machine.m1: backs_up references cl.site.s in {from_2015}, outside its"
        f" lifetime {from_2016}, {now_that}",
        "test.other: supply(machine=cl.machine.m1, site=cl.site.s): site references cl.site.s in"
        f" {from_2015}, outside its lifetime {from_2016}, {now_that}",
    ]


def test_retiring_an_entity_another_dataset_places_something_under_is_refused() -> None:
    sync(DesiredState(SAMPLE, claims=[CHILLAN, SITE_S]))
    sync(
        DesiredState(
            OTHER, edges=[Edge(GeoAdmin, "cl.site.s", "cl.commune.chillan", start="2015-03-01")]
        )
    )

    with pytest.raises(RuleViolationError) as error:
        Writer(SAMPLE).retire("cl.commune.chillan", "2020-01-01")

    assert [str(violation) for violation in error.value.violations] == [
        "test.other: cl.site.s: its edge in geo_admin in [2015-03-01T03:00:00+00:00, ∞) lies"
        " outside the lifetime [-∞, 2020-01-01T03:00:00+00:00) of its parent cl.commune.chillan,"
        " now that test.sample changes its claim of cl.commune.chillan"
    ]
    assert [commune.key for commune in Commune.objects.as_of("2021-01-01")] == [
        "cl.commune.chillan"
    ]


def site_s(capacity_mw: int, start: str) -> AttributeVersion:
    """A version of site S's attributes from `start`, operating at `capacity_mw`."""
    return AttributeVersion(
        "cl.site.s", Site, {"capacity_mw": capacity_mw, "status": "operating"}, start
    )
