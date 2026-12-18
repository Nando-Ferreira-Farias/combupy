"""Relations: typed, time-bound links between entities, which every dataset states for itself.

Machine m1 supplies a share of its output to site S (`supply`). Readers get every dataset's rows,
each with its dataset: relations have no automatic priority. Plain dates are local days in
America/Santiago.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import UTC, datetime
from decimal import Decimal

import pytest
import sqlalchemy as sa

import combupy
from combupy.models import Relation
from combupy.periods import Period
from combupy.registry import Registry
from combupy.relations import Position, position, relation
from combupy.sync import (
    Claim,
    Close,
    Dataset,
    Delete,
    DesiredState,
    Insert,
    RelationVersion,
    RuleViolationError,
    Writer,
    sync,
)
from tests.testproject.models import Facility, Machine, Site, Supply

pytestmark = pytest.mark.usefixtures("registry")

SAMPLE = Dataset("test.sample", kind="curated", timezone="America/Santiago")
OTHER = Dataset("test.other", kind="source", priority=100, timezone="America/Santiago")

SITE_S = Claim("cl.site.s", Site, "Site S", start="2015-03-01")
M1 = Claim("cl.machine.m1", Machine, "Machine 1", start="2015-03-01")
M2 = Claim("cl.machine.m2", Machine, "Machine 2", start="2015-03-01")

MARCH_1_2015_IN_CHILE = datetime(2015, 3, 1, 3, tzinfo=UTC)
JANUARY_1_2016_IN_CHILE = datetime(2016, 1, 1, 3, tzinfo=UTC)
JANUARY_1_2018_IN_CHILE = datetime(2018, 1, 1, 3, tzinfo=UTC)
JANUARY_1_2019_IN_CHILE = datetime(2019, 1, 1, 3, tzinfo=UTC)
JULY_1_2020_IN_CHILE = datetime(2020, 7, 1, 4, tzinfo=UTC)
JANUARY_1_2022_IN_CHILE = datetime(2022, 1, 1, 3, tzinfo=UTC)


def supply(
    share: object,
    start: str | None = "2015-03-01",
    end: str | None = None,
    *,
    machine: str = "cl.machine.m1",
    site: str = "cl.site.s",
) -> RelationVersion:
    """A version of the supply from `machine` to `site`."""
    return RelationVersion(Supply, {"machine": machine, "site": site}, {"share": share}, start, end)


def test_a_relation_reads_as_of_an_instant_with_the_dataset_of_each_row() -> None:
    sync(
        DesiredState(
            SAMPLE,
            claims=[SITE_S, M1],
            relations=[supply(1, end="2020-07-01"), supply("0.5", start="2020-07-01")],
        )
    )

    def supplies_as_of(instant: str) -> list[tuple[object, ...]]:
        rows = Supply.objects.as_of(instant)
        return [(s.machine, s.site, s.share, s.dataset, s.period) for s in rows]

    assert supplies_as_of("2019-01-01") == [
        (
            "cl.machine.m1",
            "cl.site.s",
            Decimal(1),
            SAMPLE,
            Period(MARCH_1_2015_IN_CHILE, JULY_1_2020_IN_CHILE),
        )
    ]
    assert supplies_as_of("2021-01-01") == [
        ("cl.machine.m1", "cl.site.s", Decimal("0.5"), SAMPLE, Period(JULY_1_2020_IN_CHILE, None))
    ]
    assert supplies_as_of("2014-01-01") == []


def test_a_read_gives_every_datasets_version_with_no_priority_between_them() -> None:
    sync(DesiredState(SAMPLE, claims=[SITE_S, M1, M2], relations=[supply(1)]))
    sync(
        DesiredState(
            OTHER,
            relations=[supply("0.6", "2018-01-01"), supply("0.4", "2018-01-01", machine=M2.key)],
        )
    )

    with combupy.as_of("2019-01-01"):
        supplies = [(s.machine, s.share, s.dataset.key) for s in Supply.objects.all()]

    assert supplies == [
        ("cl.machine.m1", Decimal(1), "test.sample"),
        ("cl.machine.m1", Decimal("0.6"), "test.other"),
        ("cl.machine.m2", Decimal("0.4"), "test.other"),
    ]


def test_a_moved_end_plans_a_close_and_a_new_share_a_delete_and_an_insert() -> None:
    def desired(version: RelationVersion) -> DesiredState:
        return DesiredState(SAMPLE, claims=[SITE_S, M1], relations=[version])

    sync(desired(supply(1)))

    again = sync(desired(supply(1)))
    ended = sync(desired(supply(1, end="2020-07-01")))
    changed = sync(desired(supply("0.5", end="2020-07-01")))

    assert again.entries == ()
    assert [(type(entry), entry.fact.subject) for entry in ended.entries] == [
        (Close, "supply(machine=cl.machine.m1, site=cl.site.s)")
    ]
    assert [type(entry) for entry in changed.entries] == [Delete, Insert]
    assert [s.share for s in Supply.objects.as_of("2019-01-01")] == [Decimal("0.5")]
    assert list(Supply.objects.as_of("2021-01-01")) == []


def violations(desired: DesiredState) -> list[str]:
    """The violations that syncing `desired` reports."""
    with pytest.raises(RuleViolationError) as error:
        sync(desired)
    return [str(violation) for violation in error.value.violations]


def test_a_relation_column_referencing_an_entity_of_the_wrong_type_names_the_column() -> None:
    site_t = Claim("cl.site.t", Site, "Site T", start="2015-03-01")
    desired = DesiredState(
        SAMPLE, claims=[SITE_S, site_t], relations=[supply(1, machine="cl.site.t")]
    )

    assert violations(desired) == [
        "test.sample: supply(machine=cl.site.t, site=cl.site.s): machine must be a machine, but"
        " cl.site.t is a site"
    ]
    assert list(Supply.objects.all()) == []


def test_overlapping_versions_for_the_same_entities_from_one_dataset_are_a_violation() -> None:
    desired = DesiredState(
        SAMPLE,
        claims=[SITE_S, M1, M2],
        relations=[
            supply(1, "2015-03-01", "2020-07-01"),
            supply("0.5", "2019-01-01"),
            supply(1, "2019-01-01", machine=M2.key),
        ],
    )

    assert violations(desired) == [
        "test.sample: supply(machine=cl.machine.m1, site=cl.site.s): its versions in"
        " [2015-03-01T03:00:00+00:00, 2020-07-01T04:00:00+00:00) and"
        " [2019-01-01T03:00:00+00:00, ∞) overlap"
    ]


def test_versions_for_the_same_entities_from_different_datasets_may_overlap() -> None:
    sync(DesiredState(SAMPLE, claims=[SITE_S, M1], relations=[supply(1)]))

    plan = sync(DesiredState(OTHER, relations=[supply("0.5", "2019-01-01")]))

    assert plan.executed


def test_the_database_refuses_overlapping_versions_from_one_dataset_written_without_combupy(
    registry: Registry,
) -> None:
    sync(DesiredState(SAMPLE, claims=[SITE_S, M1], relations=[supply(1)]))
    schema = registry.settings.REGISTRY_SCHEMA
    overlapping = sa.text(
        f'INSERT INTO "{schema}".supply (machine_id, site_id, dataset_id, valid, share)'
        " SELECT machine_id, site_id, dataset_id, tstzrange('2019-01-01', NULL), 0.5"
        f' FROM "{schema}".supply'
    )

    with pytest.raises(sa.exc.IntegrityError) as error, registry.engine.begin() as connection:
        connection.execute(overlapping)

    assert error.value.orig is not None
    assert error.value.orig.sqlstate == "23P01"  # type: ignore[attr-defined]
    assert error.value.orig.diag.constraint_name == "ex_supply"  # type: ignore[attr-defined]


def test_a_relation_naming_an_unclaimed_entity_or_outside_its_lifetime_is_a_violation() -> None:
    site_s_from_2016 = Claim("cl.site.s", Site, "Site S", start="2016-01-01")
    desired = DesiredState(
        SAMPLE,
        claims=[M1, site_s_from_2016],
        relations=[supply(1), supply(1, machine="cl.machine.m9")],
    )

    assert violations(desired) == [
        "test.sample: supply(machine=cl.machine.m1, site=cl.site.s): site references cl.site.s"
        " in [2015-03-01T03:00:00+00:00, ∞), outside its lifetime [2016-01-01T03:00:00+00:00, ∞)",
        "test.sample: supply(machine=cl.machine.m9, site=cl.site.s): machine references"
        " cl.machine.m9, which no dataset claims",
        "test.sample: supply(machine=cl.machine.m9, site=cl.site.s): site references cl.site.s"
        " in [2015-03-01T03:00:00+00:00, ∞), outside its lifetime [2016-01-01T03:00:00+00:00, ∞)",
    ]


def test_a_relation_may_name_entities_that_only_another_dataset_claims() -> None:
    sync(DesiredState(SAMPLE, claims=[SITE_S, M1]))
    sync(DesiredState(OTHER, relations=[supply(1)]))

    assert [s.dataset.key for s in Supply.objects.all()] == ["test.other"]
    assert violations(DesiredState(SAMPLE, claims=[M1])) == [
        "test.other: supply(machine=cl.machine.m1, site=cl.site.s): site references cl.site.s,"
        " which no dataset claims, now that test.sample no longer claims cl.site.s"
    ]


def test_every_problem_with_the_columns_of_relation_versions_is_reported_together() -> None:
    m1_and_s = {"machine": M1.key, "site": SITE_S.key}
    desired = DesiredState(
        SAMPLE,
        claims=[SITE_S, M1],
        relations=[
            RelationVersion("ownership", m1_and_s, {"share": 1}),
            RelationVersion(Supply, {"machine": M1.key, "owner": "cl.company.c"}, {"share": 1}),
            RelationVersion(Supply, m1_and_s, {"share": "lots", "voltage_kv": 220}),
            RelationVersion(Supply, {"machine": M1.key, "site": 7}, start="2016-01-01"),  # type: ignore[dict-item]
        ],
    )

    assert violations(desired) == [
        "test.sample: ownership(machine=cl.machine.m1, site=cl.site.s): there is no relation"
        " ownership",
        "test.sample: supply(machine=cl.machine.m1, owner=cl.company.c): supply has no entity"
        " column owner",
        "test.sample: supply(machine=cl.machine.m1, owner=cl.company.c): its version in"
        " [-∞, ∞) needs site",
        "test.sample: supply(machine=cl.machine.m1, site=cl.site.s): supply has no column"
        " voltage_kv besides its entity columns",
        "test.sample: supply(machine=cl.machine.m1, site=cl.site.s): share: 'lots' is not a number",
        "test.sample: supply(machine=cl.machine.m1, site=7): its version in"
        " [2016-01-01T03:00:00+00:00, ∞) needs share",
        "test.sample: supply(machine=cl.machine.m1, site=7): site: 7 is not an entity's key",
    ]


def test_retiring_an_entity_ends_the_datasets_relations_naming_it_in_any_entity_column() -> None:
    sync(
        DesiredState(
            SAMPLE,
            claims=[SITE_S, M1, M2],
            relations=[
                supply(1, end="2020-07-01"),
                supply("0.5", "2020-07-01"),
                supply(1, "2016-01-01", machine=M2.key),
            ],
        )
    )
    writer = Writer(SAMPLE)

    writer.retire(M1.key, "2019-01-01")
    plan = writer.retire(SITE_S.key, "2022-01-01")

    assert [(type(entry), entry.fact.subject) for entry in plan.entries] == [
        (Close, "cl.site.s"),
        (Close, "supply(machine=cl.machine.m2, site=cl.site.s)"),
    ]
    assert [(s.machine, s.period) for s in Supply.objects.as_of("2018-01-01")] == [
        (M1.key, Period(MARCH_1_2015_IN_CHILE, JANUARY_1_2019_IN_CHILE)),
        (M2.key, Period(JANUARY_1_2016_IN_CHILE, JANUARY_1_2022_IN_CHILE)),
    ]


def rows(versions: Iterable[Relation]) -> list[tuple[object, ...]]:
    """Each supply version's machine, site, share, dataset key and validity period."""
    return [(s.machine, s.site, s.share, s.dataset.key, s.period) for s in versions]  # type: ignore[attr-defined]


def test_a_relation_s_code_starts_the_same_read_as_its_class() -> None:
    sync(DesiredState(SAMPLE, claims=[SITE_S, M1, M2], relations=[supply(1)]))
    sync(DesiredState(OTHER, relations=[supply("0.6", "2018-01-01")]))

    by_code = relation("supply").as_of("2019-01-01")
    with combupy.as_of("2019-01-01"):
        inside_as_of = list(relation("supply").all())

    assert all(isinstance(version, Supply) for version in by_code)
    assert rows(by_code) == rows(Supply.objects.as_of("2019-01-01"))
    assert rows(by_code) == [
        (
            "cl.machine.m1",
            "cl.site.s",
            Decimal(1),
            "test.sample",
            Period(MARCH_1_2015_IN_CHILE, None),
        ),
        (
            "cl.machine.m1",
            "cl.site.s",
            Decimal("0.6"),
            "test.other",
            Period(JANUARY_1_2018_IN_CHILE, None),
        ),
    ]
    assert rows(inside_as_of) == rows(by_code)


def test_an_unknown_relation_code_is_a_lookup_error() -> None:
    with pytest.raises(LookupError) as error:
        relation("ownership")

    assert str(error.value) == "there is no relation ownership"


SITE_T = Claim("cl.site.t", Site, "Site T", start="2015-03-01")


M3 = Claim("cl.machine.m3", Machine, "Machine 3", start="2015-03-01")


@pytest.fixture
def supplies(registry: Registry) -> None:
    """Machine m1 supplies site S, as test.sample and test.other each say, and machine m2 supplies
    site T, as test.other says. Machine m3 supplies no site."""
    sync(DesiredState(SAMPLE, claims=[SITE_S, SITE_T, M1, M2, M3], relations=[supply(1)]))
    sync(
        DesiredState(
            OTHER,
            relations=[
                supply("0.6", "2018-01-01"),
                supply(1, "2018-01-01", machine=M2.key, site=SITE_T.key),
            ],
        )
    )


def entity_id(key: str) -> int:
    """The id of the facility `key`."""
    return Facility.objects.get(key=key).id


@pytest.mark.usefixtures("supplies")
def test_a_read_keeps_the_versions_that_name_an_entity_in_any_entity_column() -> None:
    read = relation("supply").as_of("2019-01-01")

    naming_site_s = read.naming(entity_id(SITE_S.key))
    naming_m1 = read.naming(entity_id(M1.key))
    naming_m2 = Supply.objects.as_of("2019-01-01").naming(entity_id(M2.key))
    naming_m3 = read.naming(entity_id(M3.key))

    m1_supplies = [
        ("cl.machine.m1", "cl.site.s", Decimal(1), "test.sample"),
        ("cl.machine.m1", "cl.site.s", Decimal("0.6"), "test.other"),
    ]
    assert [row[:4] for row in rows(naming_site_s)] == m1_supplies
    assert [row[:4] for row in rows(naming_m1)] == m1_supplies
    assert [row[:4] for row in rows(naming_m2)] == [
        ("cl.machine.m2", "cl.site.t", Decimal(1), "test.other")
    ]
    assert rows(naming_m3) == []


@pytest.mark.usefixtures("supplies")
def test_a_read_goes_on_after_a_version_s_position_so_that_pages_give_every_version_once() -> None:
    read = relation("supply").as_of("2019-01-01")
    every = list(read)

    pages = []
    page = read[:2]
    while page:
        pages.append(rows(page))
        page = read.after(position(page[-1]))[:2]

    assert [row[:4] for row in rows(every)] == [
        ("cl.machine.m1", "cl.site.s", Decimal(1), "test.sample"),
        ("cl.machine.m1", "cl.site.s", Decimal("0.6"), "test.other"),
        ("cl.machine.m2", "cl.site.t", Decimal(1), "test.other"),
    ]
    assert [len(page) for page in pages] == [2, 1]
    assert [row for page in pages for row in page] == rows(every)
    assert position(every[0]) == Position(("cl.machine.m1", "cl.site.s"), 0, "test.sample")
    assert position(every[0]).values() == ("cl.machine.m1", "cl.site.s", 0, "test.sample")
    assert rows(read.naming(entity_id(SITE_S.key)).after(position(every[0]))) == rows(every[1:2])
    assert rows(read.after(position(every[0]).values())) == rows(every[1:])


@pytest.mark.parametrize(
    "malformed",
    [
        ("cl.machine.m1", "cl.site.s", 0),
        ("cl.machine.m1", "cl.site.s", "0", "test.sample"),
        ("cl.machine.m1", "cl.site.s", 2**70, "test.sample"),  # A priority no dataset has.
        (),
    ],
)
@pytest.mark.usefixtures("registry")
def test_a_position_that_isn_t_one_of_the_relation_s_versions_is_refused(
    malformed: tuple[str | int, ...],
) -> None:
    expected = (
        f"{malformed!r} is not a position of a supply version: give the keys of its machine and"
        " site, then its dataset's priority and key"
    )

    with pytest.raises(ValueError, match=f"^{re.escape(expected)}$"):
        relation("supply").all().after(malformed)
