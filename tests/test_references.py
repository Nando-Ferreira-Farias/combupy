"""Code tables and typed entity references: attributes whose values come from a controlled list of
codes, or name another entity of a required entity type.

Machine m1 runs on a technology of the `technology` code table, and backs up a facility (a site or
another machine). Plain dates are local days in America/Santiago.
"""

from __future__ import annotations

import pytest

from combupy.sync import (
    AttributeVersion,
    Claim,
    Close,
    Dataset,
    DesiredState,
    Insert,
    RuleViolationError,
    Writer,
    sync,
)
from tests.testproject.models import Commune, Machine, Site

pytestmark = pytest.mark.usefixtures("registry")

SAMPLE = Dataset("test.sample", kind="curated", timezone="America/Santiago")
OTHER = Dataset("test.other", kind="source", priority=100, timezone="America/Santiago")

SITE_S = Claim("cl.site.s", Site, "Site S", start="2015-03-01")
M1 = Claim("cl.machine.m1", Machine, "Machine 1", start="2015-03-01")
M2 = Claim("cl.machine.m2", Machine, "Machine 2", start="2015-03-01")


def machine(**attributes: object) -> AttributeVersion:
    """A version of m1's machine attributes from 2015-03-01, operating unless `attributes` say
    otherwise."""
    return AttributeVersion(
        "cl.machine.m1", Machine, {"status": "operating", **attributes}, start="2015-03-01"
    )


def test_an_attribute_referencing_a_code_table_reads_back_its_code() -> None:
    desired = DesiredState(SAMPLE, claims=[M1], attributes=[machine(technology="solar")])
    sync(desired)

    [m1] = Machine.objects.as_of("2020-01-01")

    assert m1.technology == "solar"
    assert sync(desired).entries == ()


def test_an_attribute_referencing_entities_of_its_type_or_a_subtype_reads_back_their_keys() -> None:
    desired = DesiredState(
        SAMPLE,
        claims=[SITE_S, M1, M2],
        attributes=[
            machine(backs_up="cl.site.s"),
            AttributeVersion(
                "cl.machine.m2",
                Machine,
                {"status": "reserve", "backs_up": "cl.machine.m1"},
                start="2015-03-01",
            ),
        ],
    )
    sync(desired)

    machines = Machine.objects.as_of("2020-01-01")

    assert [(m.key, m.backs_up) for m in machines] == [
        ("cl.machine.m1", "cl.site.s"),
        ("cl.machine.m2", "cl.machine.m1"),
    ]
    assert sync(desired).entries == ()


def test_a_queryset_filters_and_orders_by_codes_and_referenced_keys() -> None:
    sync(
        DesiredState(
            SAMPLE,
            claims=[SITE_S, M1, M2],
            attributes=[
                machine(technology="wind", backs_up="cl.site.s"),
                AttributeVersion(
                    "cl.machine.m2",
                    Machine,
                    {"status": "operating", "technology": "solar", "backs_up": "cl.machine.m1"},
                    start="2015-03-01",
                ),
            ],
        )
    )
    in_2020 = Machine.objects.as_of("2020-01-01")

    assert [m.key for m in in_2020.filter(technology="solar")] == ["cl.machine.m2"]
    assert [m.key for m in in_2020.filter(backs_up="cl.site.s")] == ["cl.machine.m1"]
    assert [m.key for m in in_2020.order_by("technology")] == ["cl.machine.m2", "cl.machine.m1"]


def test_a_reference_may_name_an_entity_that_only_another_dataset_claims() -> None:
    sync(DesiredState(OTHER, claims=[SITE_S]))
    sync(DesiredState(SAMPLE, claims=[M1], attributes=[machine(backs_up="cl.site.s")]))

    [m1] = Machine.objects.as_of("2020-01-01")

    assert m1.backs_up == "cl.site.s"
    assert violations(DesiredState(OTHER)) == [
        "test.sample: cl.machine.m1: backs_up references cl.site.s, which no dataset claims, now"
        " that test.other no longer claims cl.site.s"
    ]


def violations(desired: DesiredState) -> list[str]:
    """The violations that syncing `desired` reports."""
    with pytest.raises(RuleViolationError) as error:
        sync(desired)
    return [str(violation) for violation in error.value.violations]


def test_a_reference_to_an_entity_of_the_wrong_type_names_the_column_types_and_key() -> None:
    chillan = Claim("cl.commune.chillan", Commune, "Chillán")
    desired = DesiredState(
        SAMPLE, claims=[M1, chillan], attributes=[machine(backs_up="cl.commune.chillan")]
    )

    assert violations(desired) == [
        "test.sample: cl.machine.m1: backs_up must be a facility, but cl.commune.chillan is"
        " a commune"
    ]
    assert list(Machine.objects.all()) == []


def test_a_reference_to_an_unclaimed_key_or_outside_the_entitys_lifetime_is_a_violation() -> None:
    site_s_from_2016 = Claim("cl.site.s", Site, "Site S", start="2016-01-01")
    desired = DesiredState(
        SAMPLE,
        claims=[M1, M2, site_s_from_2016],
        attributes=[
            machine(backs_up="cl.site.s"),
            AttributeVersion(
                "cl.machine.m2",
                Machine,
                {"status": "reserve", "backs_up": "cl.site.x"},
                start="2015-03-01",
            ),
        ],
    )

    assert violations(desired) == [
        "test.sample: cl.machine.m1: backs_up references cl.site.s in [2015-03-01T03:00:00+00:00,"
        " ∞), outside its lifetime [2016-01-01T03:00:00+00:00, ∞)",
        "test.sample: cl.machine.m2: backs_up references cl.site.x, which no dataset claims",
    ]


def test_a_code_that_its_code_table_lacks_is_a_violation() -> None:
    desired = DesiredState(SAMPLE, claims=[M1], attributes=[machine(technology="nuclear")])

    assert violations(desired) == [
        "test.sample: cl.machine.m1: technology: the code table technology has no code nuclear"
    ]


def test_setting_a_code_and_a_reference_from_an_instant_twice_changes_them_once() -> None:
    sync(DesiredState(SAMPLE, claims=[SITE_S, M1], attributes=[machine(technology="solar")]))
    writer = Writer(SAMPLE)

    changed = writer.set("cl.machine.m1", "2020-01-01", technology="wind", backs_up="cl.site.s")
    again = writer.set("cl.machine.m1", "2020-01-01", technology="wind", backs_up="cl.site.s")

    assert [type(entry) for entry in changed.entries] == [Close, Insert]
    assert again.entries == ()

    def m1_as_of(instant: str) -> tuple[str | None, str | None]:
        [m1] = Machine.objects.as_of(instant)
        return m1.technology, m1.backs_up

    assert m1_as_of("2019-01-01") == ("solar", None)
    assert m1_as_of("2021-01-01") == ("wind", "cl.site.s")
    with pytest.raises(RuleViolationError) as error:
        writer.set("cl.machine.m1", "2022-01-01", technology="nuclear")
    assert [str(violation) for violation in error.value.violations] == [
        "test.sample: cl.machine.m1: technology: the code table technology has no code nuclear"
    ]
