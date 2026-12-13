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
    Alias,
    AttributeVersion,
    Claim,
    Close,
    Dataset,
    Delete,
    DesiredState,
    Edge,
    Insert,
    Plan,
    RuleViolationError,
    Violation,
    Writer,
    sync,
)
from tests.testproject.models import AdminArea, Commune, Country, Machine, Site, SiteComposition

pytestmark = pytest.mark.usefixtures("registry")

SAMPLE = Dataset("test.sample", kind="curated", timezone="America/Santiago")
OTHER = Dataset("test.other", kind="source", priority=100, timezone="America/Santiago")

SITE_S = Claim("cl.site.s", Site, "Site S", start="2015-03-01")
SITE_T = Claim("cl.site.t", Site, "Site T", start="2018-01-01")
M1 = Claim("cl.machine.m1", Machine, "Site S machine 1", start="2015-03-01")
CHILLAN = Claim("cl.commune.chillan", Commune, "Chillán")
OLD_CUT = Alias("cl.commune.chillan", "cl.cut", "08401", end="2018-09-06")
NEW_CUT = Alias("cl.commune.chillan", "cl.cut", "16101", start="2018-09-06")

MARCH_1_2015_IN_CHILE = datetime(2015, 3, 1, 3, tzinfo=UTC)
JANUARY_1_2016_IN_CHILE = datetime(2016, 1, 1, 3, tzinfo=UTC)
JANUARY_1_2018_IN_CHILE = datetime(2018, 1, 1, 3, tzinfo=UTC)
SEPTEMBER_6_2018_IN_CHILE = datetime(2018, 9, 6, 3, tzinfo=UTC)
JANUARY_1_2020_IN_CHILE = datetime(2020, 1, 1, 3, tzinfo=UTC)
JULY_1_2020_IN_CHILE = datetime(2020, 7, 1, 4, tzinfo=UTC)
JANUARY_1_2024_IN_CHILE = datetime(2024, 1, 1, 3, tzinfo=UTC)
MARCH_1_2024_IN_CHILE = datetime(2024, 3, 1, 3, tzinfo=UTC)
JANUARY_1_2025_IN_CHILE = datetime(2025, 1, 1, 3, tzinfo=UTC)
JANUARY_1_2030_IN_CHILE = datetime(2030, 1, 1, 3, tzinfo=UTC)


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
    plan = same_as_sync(
        lambda: Writer(SAMPLE).claim("cl.site.s", Site, "Site S", start="2015-03-01"),
        DesiredState(SAMPLE, claims=[SITE_S]),
    )

    assert plan == Plan(
        dataset="test.sample",
        entries=(Insert(Claim("cl.site.s", "site", "Site S", MARCH_1_2015_IN_CHILE)),),
        created=("cl.site.s",),
        executed=True,
    )
    assert [site.key for site in Site.objects.all()] == ["cl.site.s"]


def test_claiming_an_entity_the_dataset_claims_already_changes_its_claim() -> None:
    sync(DesiredState(SAMPLE, claims=[SITE_S]))
    retired = dataclasses.replace(SITE_S, end="2030-01-01")

    plan = same_as_sync(
        lambda: Writer(SAMPLE).claim("cl.site.s", "site", "Site S", "2015-03-01", "2030-01-01"),
        DesiredState(SAMPLE, claims=[retired]),
    )

    assert plan.entries == (
        Close(Claim("cl.site.s", "site", "Site S", MARCH_1_2015_IN_CHILE), JANUARY_1_2030_IN_CHILE),
    )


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


def m1_in(site: str, start: str | datetime | None, end: str | datetime | None = None) -> Edge:
    """An edge of machine m1 in a site, as a desired state or a plan holds it."""
    return Edge("site_composition", "cl.machine.m1", site, start, end)


def test_moving_an_entity_from_an_instant_closes_its_edge_in_force_and_opens_a_new_one() -> None:
    sync(
        DesiredState(SAMPLE, claims=[SITE_S, SITE_T, M1], edges=[m1_in("cl.site.s", "2015-03-01")])
    )
    equivalent = DesiredState(
        SAMPLE,
        claims=[SITE_S, SITE_T, M1],
        edges=[m1_in("cl.site.s", "2015-03-01", "2025-01-01"), m1_in("cl.site.t", "2025-01-01")],
    )

    plan = same_as_sync(
        lambda: Writer(SAMPLE).move("cl.machine.m1", SiteComposition, "cl.site.t", "2025-01-01"),
        equivalent,
    )

    assert plan.entries == (
        Close(m1_in("cl.site.s", MARCH_1_2015_IN_CHILE), end=JANUARY_1_2025_IN_CHILE),
        Insert(m1_in("cl.site.t", JANUARY_1_2025_IN_CHILE)),
    )
    [edge] = SiteComposition.objects.as_of("2025-06-01").edges()
    assert (edge.child.key, edge.parent and edge.parent.key) == ("cl.machine.m1", "cl.site.t")


def test_a_write_that_breaks_a_rule_is_refused_with_the_violation_a_sync_would_give() -> None:
    claims = [SITE_S, M1, Claim("cl.commune.chillan", Commune, "Chillán")]
    before = DesiredState(SAMPLE, claims=claims, edges=[m1_in("cl.site.s", "2015-03-01")])
    sync(before)
    equivalent = DesiredState(
        SAMPLE,
        claims=claims,
        edges=[
            m1_in("cl.site.s", "2015-03-01", "2025-01-01"),
            m1_in("cl.commune.chillan", "2025-01-01"),
        ],
    )

    def move_m1_under_chillan(writer: Writer) -> Plan:
        return writer.move("cl.machine.m1", SiteComposition, "cl.commune.chillan", "2025-01-01")

    with pytest.raises(RuleViolationError) as error:
        move_m1_under_chillan(Writer(SAMPLE))

    assert error.value.violations == [
        Violation(
            "test.sample",
            "cl.machine.m1: site_composition does not allow a machine under a commune"
            " (cl.commune.chillan)",
        )
    ]
    assert move_m1_under_chillan(Writer(SAMPLE, dry_run=True)) == sync(equivalent, dry_run=True)
    assert sync(before, dry_run=True) == Plan("test.sample")


def test_attributes_set_where_no_version_is_in_force_need_every_value_their_type_requires() -> None:
    sync(DesiredState(SAMPLE, claims=[SITE_S]))
    equivalent = DesiredState(
        SAMPLE,
        claims=[SITE_S],
        attributes=[AttributeVersion("cl.site.s", Site, {"capacity_mw": 90}, "2016-01-01")],
    )

    with pytest.raises(RuleViolationError) as error:
        Writer(SAMPLE).set("cl.site.s", "2016-01-01", capacity_mw=90)

    assert [str(violation) for violation in error.value.violations] == [
        "test.sample: cl.site.s: its site version in [2016-01-01T03:00:00+00:00, ∞) needs status"
    ]
    assert error.value.violations == list(sync(equivalent, dry_run=True).violations)


def test_a_write_may_reference_entities_that_only_other_datasets_claim() -> None:
    sync(DesiredState(SAMPLE, claims=[SITE_S, SITE_T, M1]))
    other = Writer(OTHER)

    set_plan = other.set("cl.site.s", "2016-01-01", capacity_mw=90, status="building")
    move_plan = other.move("cl.machine.m1", SiteComposition, "cl.site.t", "2018-01-01")
    alias_plan = other.add_alias("cl.machine.m1", "cl.cen", "M1", start="2015-03-01")

    assert set_plan.entries == (Insert(site_s(90, JANUARY_1_2016_IN_CHILE, status="building")),)
    assert move_plan.entries == (Insert(m1_in("cl.site.t", JANUARY_1_2018_IN_CHILE)),)
    assert alias_plan.entries == (
        Insert(Alias("cl.machine.m1", "cl.cen", "M1", MARCH_1_2015_IN_CHILE)),
    )
    [site] = Site.objects.as_of("2017-01-01").filter(key="cl.site.s")
    assert (site.capacity_mw, site.status) == (Decimal(90), "building")
    [edge] = SiteComposition.objects.as_of("2019-01-01").edges()
    assert (edge.parent and edge.parent.key, edge.dataset) == ("cl.site.t", "test.other")


def m1_version(
    status: str, start: str | datetime | None, end: str | datetime | None = None
) -> AttributeVersion:
    """A version of machine m1's machine attributes, as a desired state or a plan holds it."""
    return AttributeVersion("cl.machine.m1", "machine", {"status": status}, start, end)


def m1_code(start: str | datetime | None, end: str | datetime | None = None) -> Alias:
    """Machine m1's code in the grid operator's scheme."""
    return Alias("cl.machine.m1", "cl.cen", "M1", start, end)


def test_retiring_an_entity_ends_its_claim_and_its_facts_and_removes_their_later_versions() -> None:
    sync(
        DesiredState(
            SAMPLE,
            claims=[SITE_S, M1],
            attributes=[
                m1_version("operating", "2015-03-01", "2025-01-01"),
                m1_version("reserve", "2025-01-01"),
            ],
            edges=[m1_in("cl.site.s", "2015-03-01")],
            aliases=[m1_code("2015-03-01")],
        )
    )
    equivalent = DesiredState(
        SAMPLE,
        claims=[SITE_S, dataclasses.replace(M1, end="2024-01-01")],
        attributes=[m1_version("operating", "2015-03-01", "2024-01-01")],
        edges=[m1_in("cl.site.s", "2015-03-01", "2024-01-01")],
        aliases=[m1_code("2015-03-01", "2024-01-01")],
    )

    plan = same_as_sync(lambda: Writer(SAMPLE).retire("cl.machine.m1", "2024-01-01"), equivalent)

    retired = JANUARY_1_2024_IN_CHILE
    assert plan.entries == (
        Delete(m1_version("reserve", JANUARY_1_2025_IN_CHILE)),
        Close(
            Claim("cl.machine.m1", "machine", "Site S machine 1", MARCH_1_2015_IN_CHILE), retired
        ),
        Close(m1_version("operating", MARCH_1_2015_IN_CHILE, JANUARY_1_2025_IN_CHILE), retired),
        Close(m1_in("cl.site.s", MARCH_1_2015_IN_CHILE), retired),
        Close(m1_code(MARCH_1_2015_IN_CHILE), retired),
    )
    assert [machine.key for machine in Machine.objects.as_of("2023-12-31")] == ["cl.machine.m1"]
    assert list(Machine.objects.as_of(retired)) == []


def test_retiring_an_entity_while_another_sits_under_it_is_refused_as_a_sync_would_refuse_it() -> (
    None
):
    sync(DesiredState(SAMPLE, claims=[SITE_S, M1], edges=[m1_in("cl.site.s", "2015-03-01")]))
    equivalent = DesiredState(
        SAMPLE,
        claims=[dataclasses.replace(SITE_S, end="2024-01-01"), M1],
        edges=[m1_in("cl.site.s", "2015-03-01")],
    )

    with pytest.raises(RuleViolationError) as error:
        Writer(SAMPLE).retire("cl.site.s", "2024-01-01")

    assert [str(violation) for violation in error.value.violations] == [
        "test.sample: cl.machine.m1: its edge in site_composition in"
        " [2015-03-01T03:00:00+00:00, ∞) lies outside the lifetime"
        " [2015-03-01T03:00:00+00:00, 2024-01-01T03:00:00+00:00) of its parent cl.site.s"
    ]
    assert error.value.violations == list(sync(equivalent, dry_run=True).violations)


def test_a_dataset_retires_only_what_it_claims_and_only_inside_its_lifetime() -> None:
    sync(DesiredState(SAMPLE, claims=[SITE_S]))
    sync(DesiredState(OTHER, claims=[SITE_T]))
    writer = Writer(SAMPLE)

    with pytest.raises(RuleViolationError) as error:
        writer.retire("cl.site.t", "2024-01-01")
    with pytest.raises(RuleViolationError) as early:
        writer.retire("cl.site.s", "2015-03-01")

    assert [str(violation) for violation in error.value.violations] == [
        "test.sample: cl.site.t: the dataset doesn't claim it, so it can't retire it"
    ]
    assert [str(violation) for violation in early.value.violations] == [
        "test.sample: cl.site.s: it can't be retired at 2015-03-01T03:00:00+00:00, which is not"
        " after the start and before the end of its claimed lifetime"
        " [2015-03-01T03:00:00+00:00, ∞)"
    ]


def test_ending_a_code_and_giving_its_successor_plan_what_a_sync_of_both_would() -> None:
    sync(
        DesiredState(
            SAMPLE, claims=[CHILLAN], aliases=[Alias("cl.commune.chillan", "cl.cut", "08401")]
        )
    )
    equivalent = DesiredState(SAMPLE, claims=[CHILLAN], aliases=[OLD_CUT, NEW_CUT])
    expected = sync(equivalent, dry_run=True)
    writer = Writer(SAMPLE)

    ended = writer.end_alias("cl.cut", "08401", "2018-09-06")
    added = writer.add_alias("cl.commune.chillan", "cl.cut", "16101", start="2018-09-06")

    assert ended.entries + added.entries == expected.entries
    assert expected.entries == (
        Close(Alias("cl.commune.chillan", "cl.cut", "08401"), SEPTEMBER_6_2018_IN_CHILE),
        Insert(Alias("cl.commune.chillan", "cl.cut", "16101", SEPTEMBER_6_2018_IN_CHILE)),
    )
    assert sync(equivalent, dry_run=True) == Plan("test.sample")


def test_setting_attributes_declared_along_an_entitys_lineage_changes_each_types_version() -> None:
    chile = Claim("cl", Country, "Chile")
    country = AttributeVersion("cl", Country, {"currency": "CLP", "timezone": "America/Santiago"})
    sync(
        DesiredState(
            SAMPLE,
            claims=[chile],
            attributes=[AttributeVersion("cl", AdminArea, {"area_km2": 756096}), country],
        )
    )
    equivalent = DesiredState(
        SAMPLE,
        claims=[chile],
        attributes=[
            AttributeVersion("cl", AdminArea, {"area_km2": 756096}, end="2020-01-01"),
            AttributeVersion("cl", AdminArea, {"area_km2": 756102}, start="2020-01-01"),
            country,
        ],
    )

    plan = same_as_sync(
        lambda: Writer(SAMPLE).set("cl", "2020-01-01", area_km2=756102, currency="CLP"),
        equivalent,
    )

    assert plan.entries == (
        Close(AttributeVersion("cl", "admin_area", {"area_km2": 756096}), JANUARY_1_2020_IN_CHILE),
        Insert(AttributeVersion("cl", "admin_area", {"area_km2": 756102}, JANUARY_1_2020_IN_CHILE)),
    )


def test_setting_attributes_of_a_key_no_dataset_claims_or_that_its_type_lacks_is_refused() -> None:
    sync(site_s_from_2020())
    writer = Writer(SAMPLE)

    with pytest.raises(RuleViolationError) as unclaimed:
        writer.set("cl.site.x", "2024-03-01", capacity_mw=145)
    with pytest.raises(RuleViolationError) as lacking:
        writer.set("cl.site.s", "2024-03-01", capacity_mw=145, voltage_kv=220, area_km2=3)

    assert [str(violation) for violation in unclaimed.value.violations] == [
        "test.sample: cl.site.x: no dataset claims it, so it can't have attributes"
    ]
    assert [str(violation) for violation in lacking.value.violations] == [
        "test.sample: cl.site.s: site has no attribute voltage_kv",
        "test.sample: cl.site.s: site has no attribute area_km2",
    ]


def test_ending_a_code_the_dataset_gives_no_entity_at_that_instant_is_refused() -> None:
    sync(DesiredState(SAMPLE, claims=[CHILLAN], aliases=[OLD_CUT]))

    with pytest.raises(RuleViolationError) as error:
        Writer(SAMPLE).end_alias("cl.cut", "08401", "2019-01-01")

    assert [str(violation) for violation in error.value.violations] == [
        "test.sample: cl.cut 08401: the dataset gives it to no entity at"
        " 2019-01-01T03:00:00+00:00, so it can't end there"
    ]


def test_an_instant_a_write_cant_read_is_a_violation_as_in_a_sync() -> None:
    sync(site_s_from_2020())

    with pytest.raises(RuleViolationError) as error:
        Writer(SAMPLE).set("cl.site.s", "2024-02-30", capacity_mw=145)

    assert [str(violation) for violation in error.value.violations] == [
        "test.sample: cl.site.s: '2024-02-30' is not a date or an ISO timestamp"
    ]


def test_a_move_that_closes_a_cycle_with_another_datasets_edges_is_refused_as_a_sync_would() -> (
    None
):
    sync(
        DesiredState(
            SAMPLE,
            claims=[SITE_S, SITE_T],
            edges=[Edge(SiteComposition, "cl.site.t", "cl.site.s", start="2019-01-01")],
        )
    )
    equivalent = DesiredState(
        OTHER, edges=[Edge(SiteComposition, "cl.site.s", "cl.site.t", start="2019-01-01")]
    )

    with pytest.raises(RuleViolationError) as error:
        Writer(OTHER).move("cl.site.s", SiteComposition, "cl.site.t", "2019-01-01")

    assert [str(violation) for violation in error.value.violations] == [
        "test.other: cl.site.s: placing it under cl.site.t in site_composition in"
        " [2019-01-01T03:00:00+00:00, ∞) makes a cycle, as test.sample places cl.site.t under"
        " cl.site.s in [2019-01-01T03:00:00+00:00, ∞)"
    ]
    assert error.value.violations == list(sync(equivalent, dry_run=True).violations)
