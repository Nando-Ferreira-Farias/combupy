"""Attributes: entity types declare them, datasets state versions of them, and reads resolve them.

The story is site S again: test.sample (priority 0) and test.other (priority 100) disagree about
its capacity. Plain dates are local days in America/Santiago.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import cast

import pytest
import sqlalchemy as sa

from combupy.query import QueryError
from combupy.registry import Registry
from combupy.sync import (
    AttributeVersion,
    Claim,
    Close,
    Dataset,
    Delete,
    DesiredState,
    Insert,
    RuleViolationError,
    sync,
)
from tests.testproject.models import AdminArea, Country, Facility, Machine, Region, Site

pytestmark = pytest.mark.usefixtures("registry")

SAMPLE = Dataset("test.sample", kind="curated", timezone="America/Santiago")
OTHER = Dataset("test.other", kind="source", priority=100, timezone="America/Santiago")
CURATED = Dataset("cl.curated", kind="curated", timezone="America/Santiago")

SITE_S = Claim("cl.site.s", Site, "Site S", start="2015-03-01")

JUNE_1_2014_IN_CHILE = datetime(2014, 6, 1, 4, tzinfo=UTC)
MARCH_1_2015_IN_CHILE = datetime(2015, 3, 1, 3, tzinfo=UTC)
JANUARY_1_2016_IN_CHILE = datetime(2016, 1, 1, 3, tzinfo=UTC)
JULY_1_2020_IN_CHILE = datetime(2020, 7, 1, 4, tzinfo=UTC)


def site(
    capacity_mw: int | None, status: str, start: str | None = None, end: str | None = None
) -> AttributeVersion:
    """A version of site S's site attributes."""
    capacity = None if capacity_mw is None else Decimal(capacity_mw)
    return AttributeVersion(
        "cl.site.s", Site, {"capacity_mw": capacity, "status": status}, start, end
    )


def site_s_as_of(instant: str) -> tuple[Decimal | None, str | None]:
    """Site S's site attributes as of `instant`."""
    [site_s] = Site.objects.as_of(instant)
    return site_s.capacity_mw, site_s.status


def test_a_read_gives_each_entity_the_attribute_version_in_force_at_the_instant() -> None:
    sync(
        DesiredState(
            SAMPLE,
            claims=[SITE_S],
            attributes=[
                AttributeVersion(
                    "cl.site.s",
                    Site,
                    {"capacity_mw": Decimal(100), "status": "operating"},
                    start="2015-03-01",
                    end="2020-07-01",
                ),
                AttributeVersion(
                    "cl.site.s",
                    Site,
                    {"capacity_mw": Decimal(130), "status": "operating"},
                    start="2020-07-01",
                ),
            ],
        )
    )

    def site_s(instant: str) -> list[tuple[str, Decimal | None, str | None]]:
        return [(site.key, site.capacity_mw, site.status) for site in Site.objects.as_of(instant)]

    assert site_s("2019-01-01") == [("cl.site.s", Decimal(100), "operating")]
    assert site_s("2021-01-01") == [("cl.site.s", Decimal(130), "operating")]


def test_a_read_gives_the_whole_version_of_the_dataset_with_the_lowest_priority_number() -> None:
    sync(
        DesiredState(
            SAMPLE,
            claims=[SITE_S],
            attributes=[
                site(None, "operating", "2015-03-01", "2020-07-01"),
                site(130, "reserve", "2020-07-01"),
            ],
        )
    )
    sync(
        DesiredState(
            OTHER,
            claims=[Claim("cl.site.s", Site, "S solar park", start="2014-06-01")],
            attributes=[site(95, "operating", "2014-06-01")],
        )
    )

    assert site_s_as_of("2014-12-01") == (Decimal(95), "operating")
    assert site_s_as_of("2016-01-01") == (None, "operating")
    assert site_s_as_of("2021-01-01") == (Decimal(130), "reserve")


def test_between_datasets_of_equal_priority_the_dataset_key_that_sorts_first_wins() -> None:
    upper = Dataset("Z.upper", kind="source")
    lower = Dataset("a.lower", kind="source")
    for dataset, capacity in [(upper, 1), (lower, 2)]:
        sync(
            DesiredState(
                dataset, claims=[SITE_S], attributes=[site(capacity, "operating", "2015-03-01")]
            )
        )

    assert site_s_as_of("2016-01-01") == (Decimal(1), "operating")


def test_moving_only_the_end_of_a_version_plans_a_close() -> None:
    sync(DesiredState(SAMPLE, claims=[SITE_S], attributes=[site(100, "operating", "2015-03-01")]))

    plan = sync(
        DesiredState(
            SAMPLE,
            claims=[SITE_S],
            attributes=[
                site(100, "operating", "2015-03-01", "2020-07-01"),
                site(130, "operating", "2020-07-01"),
            ],
        )
    )

    stored = {"capacity_mw": Decimal(100), "status": "operating"}
    assert plan.entries == (
        Close(
            AttributeVersion("cl.site.s", "site", stored, MARCH_1_2015_IN_CHILE),
            end=JULY_1_2020_IN_CHILE,
        ),
        Insert(
            AttributeVersion(
                "cl.site.s",
                "site",
                {"capacity_mw": Decimal(130), "status": "operating"},
                JULY_1_2020_IN_CHILE,
            )
        ),
    )
    assert [site_s_as_of(f"{year}-01-01") for year in (2019, 2021)] == [
        (Decimal(100), "operating"),
        (Decimal(130), "operating"),
    ]


def test_any_other_change_to_a_version_plans_a_delete_and_an_insert() -> None:
    sync(DesiredState(SAMPLE, claims=[SITE_S], attributes=[site(100, "operating", "2015-03-01")]))

    changed_value = sync(
        DesiredState(SAMPLE, claims=[SITE_S], attributes=[site(100, "reserve", "2015-03-01")])
    )
    changed_start = sync(
        DesiredState(SAMPLE, claims=[SITE_S], attributes=[site(100, "reserve", "2016-01-01")])
    )

    def stored(status: str, start: datetime) -> AttributeVersion:
        values = {"capacity_mw": Decimal(100), "status": status}
        return AttributeVersion("cl.site.s", "site", values, start)

    assert changed_value.entries == (
        Delete(stored("operating", MARCH_1_2015_IN_CHILE)),
        Insert(stored("reserve", MARCH_1_2015_IN_CHILE)),
    )
    assert changed_start.entries == (
        Delete(stored("reserve", MARCH_1_2015_IN_CHILE)),
        Insert(stored("reserve", JANUARY_1_2016_IN_CHILE)),
    )
    assert site_s_as_of("2015-06-01") == (None, None)
    assert site_s_as_of("2016-06-01") == (Decimal(100), "reserve")


def test_syncing_the_same_attribute_versions_again_plans_nothing() -> None:
    desired = DesiredState(
        SAMPLE,
        claims=[SITE_S],
        attributes=[
            site(100, "operating", "2015-03-01", "2020-07-01"),
            site(130, "reserve", "2020-07-01"),
        ],
    )
    sync(desired)

    assert sync(desired).entries == ()


def test_each_type_of_attribute_reads_back_in_its_python_type_and_syncs_again_unchanged() -> None:
    desired = DesiredState(
        SAMPLE,
        claims=[Claim("cl.machine.m1", Machine, "Machine 1", start="2015-03-01")],
        attributes=[
            AttributeVersion(
                "cl.machine.m1",
                Machine,
                {
                    "capacity_mw": 99.5,
                    "status": "operating",
                    "units": 3,
                    "efficiency": Decimal("0.42"),
                    "hybrid": True,
                    "commissioned": "2015-03-01",
                    "inspected": "2024-01-15T12:30",
                },
                start="2015-03-01",
            )
        ],
    )
    sync(desired)

    [machine] = Machine.objects.as_of("2020-01-01")

    assert (
        machine.capacity_mw,
        machine.status,
        machine.units,
        machine.efficiency,
        machine.hybrid,
        machine.commissioned,
        machine.inspected,
    ) == (
        Decimal("99.5"),
        "operating",
        3,
        0.42,
        True,
        date(2015, 3, 1),
        datetime(2024, 1, 15, 15, 30, tzinfo=UTC),
    )
    assert sync(desired).entries == ()


def violations(desired: DesiredState) -> list[str]:
    """The violations that syncing `desired` reports."""
    with pytest.raises(RuleViolationError) as error:
        sync(desired)
    return [str(violation) for violation in error.value.violations]


def test_a_version_outside_its_entitys_lifetime_is_a_violation() -> None:
    desired = DesiredState(
        SAMPLE, claims=[SITE_S], attributes=[site(100, "operating", "2010-01-01", "2016-01-01")]
    )

    assert violations(desired) == [
        "test.sample: cl.site.s: its site version in [2010-01-01T03:00:00+00:00,"
        " 2016-01-01T03:00:00+00:00) lies outside its lifetime [2015-03-01T03:00:00+00:00, ∞)"
    ]
    assert list(Site.objects.all()) == []


def test_a_version_of_an_unclaimed_key_or_of_another_types_attributes_is_a_violation() -> None:
    machine = Claim("cl.machine.m1", Machine, "Machine 1")
    desired = DesiredState(
        SAMPLE,
        claims=[machine],
        attributes=[
            site(100, "operating", "2015-03-01"),
            AttributeVersion("cl.machine.m1", Site, {"status": "operating"}),
        ],
    )

    assert violations(desired) == [
        "test.sample: cl.site.s: no dataset claims it, so it can't have site attributes",
        "test.sample: cl.machine.m1: it is a machine, not a site, so it can't have site attributes",
    ]


def test_every_problem_with_the_values_of_versions_is_reported_together() -> None:
    def version(type: str, **attributes: object) -> AttributeVersion:
        return AttributeVersion("cl.site.s", type, attributes, start="2016-01-01")

    desired = DesiredState(
        SAMPLE,
        claims=[SITE_S],
        attributes=[
            version("planet", mass=1),
            version("facility", status="operating"),
            version("site", status="operating", voltage_kv=220),
            version("site", capacity_mw=100),
            version("site", capacity_mw="lots", status=7),
        ],
    )

    assert violations(desired) == [
        "test.sample: cl.site.s: there is no entity type planet",
        "test.sample: cl.site.s: the entity type facility has no attributes",
        "test.sample: cl.site.s: site has no attribute voltage_kv",
        "test.sample: cl.site.s: its site version in [2016-01-01T03:00:00+00:00, ∞) needs status",
        "test.sample: cl.site.s: capacity_mw: 'lots' is not a number",
        "test.sample: cl.site.s: status: 7 is not text",
    ]


def test_overlapping_versions_from_one_dataset_are_a_violation() -> None:
    desired = DesiredState(
        SAMPLE,
        claims=[SITE_S],
        attributes=[
            site(100, "operating", "2015-03-01", "2020-07-01"),
            site(130, "operating", "2019-01-01"),
        ],
    )

    assert violations(desired) == [
        "test.sample: cl.site.s: its site versions in [2015-03-01T03:00:00+00:00,"
        " 2020-07-01T04:00:00+00:00) and [2019-01-01T03:00:00+00:00, ∞) overlap"
    ]


def test_the_database_refuses_overlapping_versions_from_one_dataset_written_without_combupy(
    registry: Registry,
) -> None:
    sync(DesiredState(SAMPLE, claims=[SITE_S], attributes=[site(100, "operating", "2015-03-01")]))
    schema = registry.settings.REGISTRY_SCHEMA
    overlapping = sa.text(
        f'INSERT INTO "{schema}".site (entity_id, dataset_id, valid, status)'
        " SELECT entity_id, dataset_id, tstzrange('2019-01-01', NULL), 'reserve'"
        f' FROM "{schema}".site'
    )

    with pytest.raises(sa.exc.IntegrityError) as error, registry.engine.begin() as connection:
        connection.execute(overlapping)

    assert error.value.orig is not None
    assert error.value.orig.sqlstate == "23P01"  # type: ignore[attr-defined]
    assert error.value.orig.diag.constraint_name == "ex_site"  # type: ignore[attr-defined]


def test_a_subtypes_attributes_read_together_with_its_parent_types() -> None:
    sync(
        DesiredState(
            CURATED,
            claims=[Claim("cl", Country, "Chile")],
            attributes=[
                AttributeVersion("cl", Country, {"currency": "CLP", "timezone": "America/Santiago"})
            ],
        )
    )
    sync(
        DesiredState(
            SAMPLE,
            claims=[Claim("cl.region.nuble", "region", "Ñuble", start="2018-09-06")],
            attributes=[
                AttributeVersion("cl", AdminArea, {"area_km2": Decimal("752842.93")}),
                AttributeVersion(
                    "cl.region.nuble", AdminArea, {"area_km2": Decimal("13089.22")}, "2018-09-06"
                ),
            ],
        )
    )

    [chile] = Country.objects.all()
    areas = AdminArea.objects.as_of("2019-01-01")

    assert (chile.area_km2, chile.currency, chile.timezone) == (
        Decimal("752842.93"),
        "CLP",
        "America/Santiago",
    )
    assert [(type(area), area.key, area.area_km2) for area in areas] == [
        (Country, "cl", Decimal("752842.93")),
        (Region, "cl.region.nuble", Decimal("13089.22")),
    ]
    assert [area.currency for area in areas if isinstance(area, Country)] == ["CLP"]


def test_a_parent_types_read_gives_each_entity_the_attributes_of_its_own_type() -> None:
    sync(
        DesiredState(
            SAMPLE,
            claims=[SITE_S, Claim("cl.machine.m1", Machine, "Machine 1", start="2015-03-01")],
            attributes=[
                site(100, "operating", "2015-03-01"),
                AttributeVersion(
                    "cl.machine.m1", Machine, {"status": "reserve", "units": 2}, "2015-03-01"
                ),
            ],
        )
    )

    facilities = Facility.objects.as_of("2016-01-01")

    assert [(type(f), f.key, cast(Machine | Site, f).status) for f in facilities] == [
        (Machine, "cl.machine.m1", "reserve"),
        (Site, "cl.site.s", "operating"),
    ]
    assert [getattr(f, "units", "not a machine attribute") for f in facilities] == [
        2,
        "not a machine attribute",
    ]


@pytest.fixture
def machines(registry: Registry) -> None:
    """Three machines in 2020: m1 (100 MW, operating), m2 (50 MW, reserve), m3 (no capacity)."""

    def machine(number: int, capacity_mw: int | None, status: str) -> AttributeVersion:
        capacity = None if capacity_mw is None else Decimal(capacity_mw)
        values = {"capacity_mw": capacity, "status": status}
        return AttributeVersion(f"cl.machine.m{number}", Machine, values, start="2015-03-01")

    sync(
        DesiredState(
            SAMPLE,
            claims=[
                Claim(f"cl.machine.m{n}", Machine, f"Machine {n}", start="2015-03-01")
                for n in (1, 2, 3)
            ],
            attributes=[
                machine(1, 100, "operating"),
                machine(2, 50, "reserve"),
                machine(3, None, "operating"),
            ],
        )
    )


@pytest.mark.usefixtures("machines")
def test_a_queryset_filters_by_attributes() -> None:
    in_2020 = Machine.objects.as_of("2020-01-01")

    def keys(machines: Iterable[Machine]) -> list[str]:
        return [machine.key.removeprefix("cl.machine.") for machine in machines]

    assert keys(in_2020.filter(status="operating")) == ["m1", "m3"]
    assert keys(in_2020.filter(status="operating", capacity_mw__gte=60)) == ["m1"]
    assert keys(in_2020.filter(capacity_mw__lt="60")) == ["m2"]
    assert keys(in_2020.filter(capacity_mw__isnull=True)) == ["m3"]
    assert keys(in_2020.filter(status__in=["reserve", "retired"])) == ["m2"]
    assert keys(in_2020.filter(capacity_mw__gt=60).filter(name="Machine 2")) == []
    assert keys(Machine.objects.as_of("2014-01-01").filter(status="operating")) == []


@pytest.mark.usefixtures("machines")
def test_a_queryset_orders_by_attributes_with_missing_values_last() -> None:
    in_2020 = Machine.objects.as_of("2020-01-01")

    assert [m.key for m in in_2020.order_by("capacity_mw")] == [
        "cl.machine.m2",
        "cl.machine.m1",
        "cl.machine.m3",
    ]
    assert [m.key for m in in_2020.order_by("status", "-capacity_mw")] == [
        "cl.machine.m1",
        "cl.machine.m3",
        "cl.machine.m2",
    ]


@pytest.mark.usefixtures("machines")
def test_get_fetches_one_entity_by_key_or_id() -> None:
    m2 = Machine.objects.get(key="cl.machine.m2")

    assert Machine.objects.as_of("2020-01-01").get(id=m2.id).status == "reserve"
    with pytest.raises(
        Machine.DoesNotExist, match=r"no machine entity matches key='cl\.machine\.m9'"
    ):
        Machine.objects.get(key="cl.machine.m9")
    with pytest.raises(
        Machine.MultipleEntitiesReturned, match="2 machine entities match status='operating'"
    ):
        Machine.objects.get(status="operating")


def test_an_entitys_claims_and_every_datasets_attribute_versions_stay_readable() -> None:
    sync(
        DesiredState(
            SAMPLE,
            claims=[SITE_S],
            attributes=[
                site(100, "operating", "2015-03-01", "2020-07-01"),
                site(130, "operating", "2020-07-01"),
            ],
        )
    )
    sync(
        DesiredState(
            OTHER,
            claims=[Claim("cl.site.s", Site, "S solar park", start="2014-06-01")],
            attributes=[site(95, "operating", "2014-06-01")],
        )
    )

    site_s = Site.objects.get(key="cl.site.s")

    def version(capacity_mw: int, start: datetime, end: datetime | None = None) -> AttributeVersion:
        values = {"capacity_mw": Decimal(capacity_mw), "status": "operating"}
        return AttributeVersion("cl.site.s", "site", values, start, end)

    assert site_s.claims() == [
        (SAMPLE, Claim("cl.site.s", "site", "Site S", MARCH_1_2015_IN_CHILE)),
        (OTHER, Claim("cl.site.s", "site", "S solar park", JUNE_1_2014_IN_CHILE)),
    ]
    assert site_s.attribute_versions() == [
        (OTHER, version(95, JUNE_1_2014_IN_CHILE)),
        (SAMPLE, version(100, MARCH_1_2015_IN_CHILE, JULY_1_2020_IN_CHILE)),
        (SAMPLE, version(130, JULY_1_2020_IN_CHILE)),
    ]


def test_syncing_an_empty_desired_state_removes_the_datasets_versions_with_its_entities() -> None:
    sync(DesiredState(SAMPLE, claims=[SITE_S], attributes=[site(100, "operating", "2015-03-01")]))

    plan = sync(DesiredState(SAMPLE))

    assert [type(entry) for entry in plan.entries] == [Delete, Delete]
    assert plan.removed == ("cl.site.s",)
    assert list(Site.objects.all()) == []


def test_another_datasets_versions_keep_an_entity_from_losing_its_last_claim() -> None:
    sync(DesiredState(SAMPLE, claims=[SITE_S]))
    sync(DesiredState(OTHER, attributes=[site(95, "operating", "2015-03-01")]))

    assert violations(DesiredState(SAMPLE)) == [
        "test.other: cl.site.s: no dataset claims it, so it can't have site attributes, now that"
        " test.sample no longer claims cl.site.s"
    ]


@pytest.mark.usefixtures("machines")
def test_a_read_naming_what_its_type_does_not_have_raises_a_query_error() -> None:
    with pytest.raises(QueryError, match="machine entities have no voltage_kv"):
        list(Machine.objects.filter(voltage_kv=220))
    with pytest.raises(QueryError, match="facility entities have no status"):
        list(Facility.objects.order_by("status"))
    with pytest.raises(QueryError, match="capacity_mw__near: there is no lookup near"):
        list(Machine.objects.filter(capacity_mw__near=100))
    with pytest.raises(QueryError, match="capacity_mw__gt: 'lots' is not a number"):
        list(Machine.objects.filter(capacity_mw__gt="lots"))
    with pytest.raises(QueryError, match="status__in needs a collection of values"):
        list(Machine.objects.filter(status__in="operating"))
