"""Aliases: another system's codes for entities, each code meaning one entity at a time.

The story is Chillán's CUT code (scheme `cl.cut`), which changed from 08401 to 16101 when the Ñuble
region was created on 2018-09-06 (a local day in America/Santiago), while its key stayed
`cl.commune.chillan`.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
import sqlalchemy as sa
from psycopg.errors import ExclusionViolation

import combupy
from combupy.query import by_alias
from combupy.registry import Registry
from combupy.sync import (
    Alias,
    Claim,
    Close,
    Dataset,
    Delete,
    DesiredState,
    Insert,
    RuleViolationError,
    Violation,
    sync,
)
from tests.support import copy_rows_without_combupy
from tests.testproject.models import Commune, Machine, Province, Site

pytestmark = pytest.mark.usefixtures("registry")

SAMPLE = Dataset("test.sample", kind="curated", timezone="America/Santiago")
OTHER = Dataset("test.other", kind="source", priority=100, timezone="America/Santiago")

CHILLAN = Claim("cl.commune.chillan", Commune, "Chillán")
OLD_CUT = Alias("cl.commune.chillan", "cl.cut", "08401", end="2018-09-06")
NEW_CUT = Alias("cl.commune.chillan", "cl.cut", "16101", start="2018-09-06")

SEPTEMBER_6_2018_IN_CHILE = datetime(2018, 9, 6, 3, tzinfo=UTC)


def commune_coded(code: str, instant: datetime | str) -> str | None:
    """The key of the commune that the CUT code `code` meant at `instant`."""
    commune = Commune.objects.as_of(instant).by_alias("cl.cut", code)
    return None if commune is None else commune.key


def test_a_code_finds_the_entity_it_meant_at_the_instant() -> None:
    sync(DesiredState(SAMPLE, claims=[CHILLAN], aliases=[OLD_CUT, NEW_CUT]))

    assert [commune_coded("08401", "2018-01-01"), commune_coded("08401", "2019-01-01")] == [
        "cl.commune.chillan",
        None,
    ]
    assert [commune_coded("16101", "2017-01-01"), commune_coded("16101", "2019-01-01")] == [
        None,
        "cl.commune.chillan",
    ]


def test_a_code_changes_at_the_start_of_the_local_day() -> None:
    sync(DesiredState(SAMPLE, claims=[CHILLAN], aliases=[OLD_CUT, NEW_CUT]))
    last_minute = datetime(2018, 9, 6, 2, 59, tzinfo=UTC)
    new_day = datetime(2018, 9, 6, 3, tzinfo=UTC)

    assert [commune_coded("08401", last_minute), commune_coded("16101", last_minute)] == [
        "cl.commune.chillan",
        None,
    ]
    assert [commune_coded("08401", new_day), commune_coded("16101", new_day)] == [
        None,
        "cl.commune.chillan",
    ]


def test_a_code_read_inside_as_of_finds_the_entity_it_meant_at_that_instant() -> None:
    sync(DesiredState(SAMPLE, claims=[CHILLAN], aliases=[OLD_CUT]))

    with combupy.as_of("2018-01-01"):
        then = Commune.objects.by_alias("cl.cut", "08401")
    now = Commune.objects.by_alias("cl.cut", "08401")

    assert then is not None
    assert then.key == "cl.commune.chillan"
    assert now is None


def test_two_datasets_giving_one_code_to_different_entities_at_once_is_refused() -> None:
    site_s = Claim("cl.site.s", Site, "Site S", "2015-03-01")
    sync(DesiredState(SAMPLE, claims=[CHILLAN, site_s], aliases=[OLD_CUT, NEW_CUT]))

    with pytest.raises(RuleViolationError) as error:
        sync(DesiredState(OTHER, aliases=[Alias("cl.site.s", "cl.cut", "16101", "2020-01-01")]))

    assert error.value.violations == [
        Violation(
            "test.other",
            "cl.site.s: cl.cut 16101 can't be its alias in [2020-01-01T03:00:00+00:00, ∞):"
            " test.sample already gives cl.cut 16101 to cl.commune.chillan in"
            " [2018-09-06T03:00:00+00:00, ∞)",
        )
    ]
    assert commune_coded("16101", "2021-01-01") == "cl.commune.chillan"
    assert Site.objects.as_of("2021-01-01").by_alias("cl.cut", "16101") is None


def test_two_datasets_giving_one_code_to_the_same_entity_at_once_is_refused_too() -> None:
    sync(DesiredState(SAMPLE, claims=[CHILLAN], aliases=[OLD_CUT]))
    also_new_cut = Alias("cl.commune.chillan", "cl.cut", "16101", start="2019-01-01")
    sync(DesiredState(OTHER, aliases=[also_new_cut]))

    with pytest.raises(RuleViolationError) as error:
        sync(DesiredState(SAMPLE, claims=[CHILLAN], aliases=[OLD_CUT, NEW_CUT]))

    assert [str(violation) for violation in error.value.violations] == [
        "test.sample: cl.commune.chillan: cl.cut 16101 can't be its alias in"
        " [2018-09-06T03:00:00+00:00, ∞): test.other already gives cl.cut 16101 to"
        " cl.commune.chillan in [2019-01-01T03:00:00+00:00, ∞)"
    ]


def test_the_database_itself_refuses_overlapping_versions_of_a_code_written_without_combupy(
    registry: Registry,
) -> None:
    sync(DesiredState(SAMPLE, claims=[CHILLAN], aliases=[NEW_CUT]))

    with pytest.raises(sa.exc.IntegrityError) as error:
        copy_rows_without_combupy(registry, "entity_alias")

    assert isinstance(error.value.orig, ExclusionViolation)  # SQLSTATE 23P01
    assert commune_coded("16101", "2021-01-01") == "cl.commune.chillan"


def test_ending_a_code_plans_a_close_and_its_successor_an_insert() -> None:
    open_old_cut = Alias("cl.commune.chillan", "cl.cut", "08401")
    sync(DesiredState(SAMPLE, claims=[CHILLAN], aliases=[open_old_cut]))

    plan = sync(DesiredState(SAMPLE, claims=[CHILLAN], aliases=[OLD_CUT, NEW_CUT]))

    assert plan.entries == (
        Close(open_old_cut, end=SEPTEMBER_6_2018_IN_CHILE),
        Insert(Alias("cl.commune.chillan", "cl.cut", "16101", SEPTEMBER_6_2018_IN_CHILE)),
    )
    assert [commune_coded("08401", "2019-01-01"), commune_coded("16101", "2019-01-01")] == [
        None,
        "cl.commune.chillan",
    ]


def test_giving_a_code_to_another_entity_moves_it_even_with_no_delete() -> None:
    pinto = Claim("cl.commune.pinto", Commune, "Pinto")
    sync(DesiredState(SAMPLE, claims=[CHILLAN, pinto], aliases=[NEW_CUT]))

    plan = sync(
        DesiredState(
            SAMPLE,
            claims=[CHILLAN, pinto],
            aliases=[Alias("cl.commune.pinto", "cl.cut", "16101", start="2018-09-06")],
        ),
        no_delete=True,
    )

    assert plan.entries == (
        Delete(Alias("cl.commune.chillan", "cl.cut", "16101", SEPTEMBER_6_2018_IN_CHILE)),
        Insert(Alias("cl.commune.pinto", "cl.cut", "16101", SEPTEMBER_6_2018_IN_CHILE)),
    )
    assert commune_coded("16101", "2019-01-01") == "cl.commune.pinto"


def test_an_alias_of_a_key_that_no_dataset_claims_is_a_violation() -> None:
    with pytest.raises(RuleViolationError) as error:
        sync(DesiredState(SAMPLE, aliases=[OLD_CUT]))

    assert [str(violation) for violation in error.value.violations] == [
        "test.sample: cl.commune.chillan: no dataset claims it, so it can't have the alias"
        " cl.cut 08401"
    ]


def test_an_alias_outside_its_entitys_lifetime_is_a_violation() -> None:
    province = Claim("cl.province.nuble", Province, "Ñuble", end="2018-09-06")
    open_code = Alias("cl.province.nuble", "cl.cut", "084", start="2000-01-01")

    with pytest.raises(RuleViolationError) as error:
        sync(DesiredState(SAMPLE, claims=[province], aliases=[open_code]))

    assert [str(violation) for violation in error.value.violations] == [
        "test.sample: cl.province.nuble: its alias cl.cut 084 in [2000-01-01T03:00:00+00:00, ∞)"
        " lies outside its lifetime [-∞, 2018-09-06T03:00:00+00:00)"
    ]


def test_a_code_finds_the_entity_it_meant_whatever_its_entity_type() -> None:
    """The grid operator's code 101 (scheme `cl.cen`) named machine m1 until site S, which m1
    supplies, took the code over on 2020-07-01."""
    site_s = Claim("cl.site.s", Site, "Site S", "2015-03-01")
    m1 = Claim("cl.machine.m1", Machine, "Machine 1", "2015-03-01")
    sync(
        DesiredState(
            SAMPLE,
            claims=[site_s, m1],
            aliases=[
                Alias("cl.machine.m1", "cl.cen", "101", "2015-03-01", "2020-07-01"),
                Alias("cl.site.s", "cl.cen", "101", "2020-07-01"),
            ],
        )
    )

    before = by_alias("cl.cen", "101", "2020-06-01")
    after = by_alias("cl.cen", "101", "2020-08-01")
    with combupy.as_of("2020-06-01"):
        inside_as_of = by_alias("cl.cen", "101")

    assert isinstance(before, Machine)
    assert before.key == "cl.machine.m1"
    assert before == Machine.objects.as_of("2020-06-01").by_alias("cl.cen", "101")
    assert isinstance(after, Site)
    assert after.key == "cl.site.s"
    assert after == Site.objects.as_of("2020-08-01").by_alias("cl.cen", "101")
    assert inside_as_of == before
    assert by_alias("cl.cen", "101") == after
    assert by_alias("cl.cen", "101", "2015-02-28") is None
    assert by_alias("cl.cen", "102", "2020-08-01") is None
    with pytest.raises(LookupError, match=r"^there is no alias scheme cl\.unknown$"):
        by_alias("cl.unknown", "101", "2020-08-01")  # No dataset uses the scheme.
