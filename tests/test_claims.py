"""Several datasets claiming the same keys: one shared entity, resolved from its claims.

The story is site S, which two datasets disagree about: test.sample (priority 0) calls it
"Site S" from 2015-03-01, and test.other (priority 100) calls it "S solar park" from 2014-06-01.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime

import pytest

from combupy.hierarchies import Ancestor
from combupy.periods import Period
from combupy.sync import (
    AttributeVersion,
    Claim,
    Dataset,
    Delete,
    DesiredState,
    Edge,
    Insert,
    RuleViolationError,
    Violation,
    sync,
    sync_all,
)
from tests.testproject.models import Facility, Machine, Site, SiteComposition, SolarPark, WindFarm

pytestmark = pytest.mark.usefixtures("registry")

SAMPLE = Dataset("test.sample", kind="curated", timezone="America/Santiago")
OTHER = Dataset("test.other", kind="source", priority=100, timezone="America/Santiago")

JUNE_1_2014_IN_CHILE = datetime(2014, 6, 1, 4, tzinfo=UTC)
MARCH_1_2015_IN_CHILE = datetime(2015, 3, 1, 3, tzinfo=UTC)

SITE_S = Claim("cl.site.s", Site, "Site S", start="2015-03-01")


def test_datasets_claiming_one_key_share_one_entity_named_by_the_lowest_priority_number() -> None:
    sync(DesiredState(OTHER, claims=[Claim("cl.site.s", Site, "S solar park", "2014-06-01")]))

    plan = sync(DesiredState(SAMPLE, claims=[Claim("cl.site.s", Site, "Site S", "2015-03-01")]))

    assert plan.created == ()
    assert [(site.key, site.name) for site in Site.objects.all()] == [("cl.site.s", "Site S")]
    assert [site.lifetime for site in Site.objects.all()] == [Period(JUNE_1_2014_IN_CHILE, None)]


def test_a_lifetime_runs_from_the_earliest_claim_start_to_the_latest_end_across_a_gap() -> None:
    sync(DesiredState(SAMPLE, claims=[Claim("cl.site.s", Site, "S", "2010-01-01", "2012-01-01")]))
    sync(DesiredState(OTHER, claims=[Claim("cl.site.s", Site, "S", "2015-01-01", "2018-01-01")]))

    def exists(instant: str) -> bool:
        return [site.key for site in Site.objects.as_of(instant)] == ["cl.site.s"]

    assert [exists(f"{year}-06-01") for year in (2009, 2010, 2013, 2017, 2018)] == [
        False,
        True,
        True,
        True,
        False,
    ]


def test_an_entity_resolves_again_as_claims_go_and_is_removed_with_its_last_claim() -> None:
    sync(DesiredState(OTHER, claims=[Claim("cl.site.s", Site, "S solar park", "2014-06-01")]))
    sync(DesiredState(SAMPLE, claims=[Claim("cl.site.s", Site, "Site S", "2015-03-01")]))

    first = sync(DesiredState(SAMPLE))
    remaining = [(site.name, site.lifetime) for site in Site.objects.all()]
    last = sync(DesiredState(OTHER))

    assert first.removed == ()
    assert remaining == [("S solar park", Period(JUNE_1_2014_IN_CHILE, None))]
    assert last.removed == ("cl.site.s",)
    assert list(Site.objects.all()) == []


def test_an_entity_keeps_its_id_while_its_claims_change() -> None:
    sync(DesiredState(OTHER, claims=[Claim("cl.site.s", Site, "S solar park", "2014-06-01")]))
    ids = [site.id for site in Site.objects.all()]

    sync(DesiredState(SAMPLE, claims=[Claim("cl.site.s", Site, "Site S", "2015-03-01")]))
    ids += [site.id for site in Site.objects.all()]
    sync(DesiredState(OTHER, claims=[Claim("cl.site.s", Site, "S solar park", "2012-01-01")]))
    ids += [site.id for site in Site.objects.all()]
    sync(DesiredState(OTHER))
    ids += [site.id for site in Site.objects.all()]

    assert len(ids) == 4
    assert len(set(ids)) == 1


def test_a_claim_of_an_existing_key_as_another_entity_type_is_refused() -> None:
    sync(DesiredState(SAMPLE, claims=[Claim("cl.site.t", Site, "Site T")]))

    with pytest.raises(RuleViolationError) as error:
        sync(DesiredState(OTHER, claims=[Claim("cl.site.t", Machine, "Machine T")]))

    assert error.value.violations == [
        Violation("test.other", "cl.site.t: it is a site, so it can't be claimed as a machine")
    ]
    assert [(type(f), f.name) for f in Facility.objects.all()] == [(Site, "Site T")]


def test_even_an_entitys_only_claimant_cant_claim_it_as_a_type_off_its_lineage() -> None:
    sync(DesiredState(SAMPLE, claims=[Claim("cl.site.t", Site, "Site T")]))
    site_t = next(iter(Site.objects.all()))

    with pytest.raises(RuleViolationError) as error:
        sync(DesiredState(SAMPLE, claims=[Claim("cl.site.t", Machine, "Machine T")]))
    sync(DesiredState(SAMPLE))
    sync(DesiredState(SAMPLE, claims=[Claim("cl.site.t", Machine, "Machine T")]))

    assert [str(violation) for violation in error.value.violations] == [
        "test.sample: cl.site.t: it is a site, so it can't be claimed as a machine"
    ]
    machine_t = next(iter(Machine.objects.all()))
    assert (machine_t.key, machine_t.name) == ("cl.site.t", "Machine T")
    assert machine_t.id != site_t.id


def test_a_dataset_narrows_an_entity_to_a_subtype_which_keeps_its_key_id_facts_and_references() -> (
    None
):
    status = AttributeVersion("cl.site.s", Site, {"status": "operating"}, start="2015-03-01")
    sync(DesiredState(SAMPLE, claims=[SITE_S], attributes=[status]))
    sync(
        DesiredState(
            OTHER,
            claims=[Claim("cl.machine.m1", Machine, "Machine 1", "2015-03-01")],
            edges=[Edge(SiteComposition, "cl.machine.m1", "cl.site.s", start="2015-03-01")],
        )
    )
    site_s = Site.objects.as_of("2020-01-01").get(key="cl.site.s")
    tracking = AttributeVersion("cl.site.s", SolarPark, {"tracking": True}, start="2015-03-01")

    plan = sync(
        DesiredState(
            SAMPLE,
            claims=[dataclasses.replace(SITE_S, type=SolarPark)],
            attributes=[status, tracking],
        )
    )

    assert plan.entries == (
        Delete(Claim("cl.site.s", "site", "Site S", MARCH_1_2015_IN_CHILE)),
        Insert(Claim("cl.site.s", "solar_park", "Site S", MARCH_1_2015_IN_CHILE)),
        Insert(
            AttributeVersion("cl.site.s", "solar_park", {"tracking": True}, MARCH_1_2015_IN_CHILE)
        ),
    )
    solar_park = SolarPark.objects.as_of("2020-01-01").get(key="cl.site.s")
    assert (solar_park.id, solar_park.status, solar_park.tracking) == (site_s.id, "operating", True)
    assert SiteComposition.objects.as_of("2020-01-01").ancestors("cl.machine.m1") == [
        Ancestor(solar_park, 1)
    ]


def test_datasets_may_claim_one_key_as_a_type_and_its_subtype_and_the_subtype_is_its_type() -> None:
    sync(DesiredState(OTHER, claims=[Claim("cl.site.s", Site, "S solar park", "2014-06-01")]))

    sync(DesiredState(SAMPLE, claims=[Claim("cl.site.s", SolarPark, "Site S", "2015-03-01")]))
    [solar_park] = Site.objects.all()
    claims = [(dataset.key, claim.type) for dataset, claim in solar_park.claims()]
    sync(DesiredState(SAMPLE))
    [site] = Site.objects.all()

    assert (type(solar_park), solar_park.name) == (SolarPark, "Site S")
    assert claims == [("test.sample", "solar_park"), ("test.other", "site")]
    assert (type(site), site.id) == (Site, solar_park.id)


def test_claims_of_one_key_as_types_off_one_lineage_are_refused() -> None:
    sync(DesiredState(SAMPLE, claims=[Claim("cl.site.s", SolarPark, "Site S")]))

    with pytest.raises(RuleViolationError) as narrowed_apart:
        sync(DesiredState(OTHER, claims=[Claim("cl.site.s", WindFarm, "S wind farm")]))
    with pytest.raises(RuleViolationError) as claimed_apart:
        sync_all(
            [
                DesiredState(SAMPLE, claims=[Claim("cl.site.t", SolarPark, "Site T")]),
                DesiredState(OTHER, claims=[Claim("cl.site.t", WindFarm, "T wind farm")]),
            ]
        )

    assert [str(violation) for violation in narrowed_apart.value.violations] == [
        "test.other: cl.site.s: it is a solar_park, so it can't be claimed as a wind_farm"
    ]
    assert [str(violation) for violation in claimed_apart.value.violations] == [
        "test.other: cl.site.t: test.sample claims it as a solar_park, so it can't be claimed as a"
        " wind_farm"
    ]


def test_an_abstract_type_may_be_claimed_only_where_another_claim_narrows_the_entity() -> None:
    sync(DesiredState(SAMPLE, claims=[Claim("cl.site.s", Site, "Site S")]))

    sync(DesiredState(OTHER, claims=[Claim("cl.site.s", Facility, "S facility")]))
    with pytest.raises(RuleViolationError) as error:
        sync(DesiredState(SAMPLE))

    assert [type(facility) for facility in Facility.objects.all()] == [Site]
    assert [str(violation) for violation in error.value.violations] == [
        "test.other: cl.site.s: facility is an abstract type, so no entity can have it as its own"
        " type"
    ]


def test_an_entity_type_change_is_checked_against_every_rule_that_depends_on_the_type() -> None:
    tracking = AttributeVersion("cl.site.s", SolarPark, {"tracking": True})
    sync(
        DesiredState(
            SAMPLE, claims=[Claim("cl.site.s", SolarPark, "Site S")], attributes=[tracking]
        )
    )

    with pytest.raises(RuleViolationError) as error:
        sync(
            DesiredState(SAMPLE, claims=[Claim("cl.site.s", Site, "Site S")], attributes=[tracking])
        )

    assert [str(violation) for violation in error.value.violations] == [
        "test.sample: cl.site.s: it is a site, not a solar_park, so it can't have solar_park"
        " attributes"
    ]


def site_names() -> list[str]:
    return [site.name for site in Site.objects.all()]


def test_a_change_of_priority_alone_names_the_entities_again() -> None:
    other = DesiredState(OTHER, claims=[Claim("cl.site.s", Site, "S solar park", "2014-06-01")])
    sync(other)
    sync(DesiredState(SAMPLE, claims=[Claim("cl.site.s", Site, "Site S", "2015-03-01")]))
    named_before = site_names()

    plan = sync(dataclasses.replace(other, dataset=dataclasses.replace(OTHER, priority=-1)))

    assert plan.entries == ()
    assert named_before == ["Site S"]
    assert site_names() == ["S solar park"]


def test_between_datasets_of_equal_priority_the_dataset_key_that_sorts_first_names_it() -> None:
    a, b = Dataset("test.a", kind="curated"), Dataset("test.b", kind="curated")
    sync(DesiredState(b, claims=[Claim("cl.site.s", Site, "Site S, by b")]))
    sync(DesiredState(a, claims=[Claim("cl.site.s", Site, "Site S, by a")]))
    named_after_a = site_names()

    sync(DesiredState(b, claims=[Claim("cl.site.s", Site, "Site S, by b again")]))

    assert named_after_a == site_names() == ["Site S, by a"]


def test_dataset_keys_sort_by_code_point_so_capitals_come_before_small_letters() -> None:
    sync(DesiredState(Dataset("test.a", kind="curated"), claims=[Claim("cl.site.s", Site, "a")]))
    sync(DesiredState(Dataset("test.Z", kind="curated"), claims=[Claim("cl.site.s", Site, "Z")]))

    assert site_names() == ["Z"]
