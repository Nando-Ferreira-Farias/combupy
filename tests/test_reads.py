"""Reading the registry as of an instant: `<EntityType>.objects` and `combupy.as_of`."""

from __future__ import annotations

import re
from datetime import UTC, datetime

import pytest

import combupy
from combupy.periods import PeriodError
from combupy.query import entities, entity
from combupy.registry import Registry
from combupy.sync import Claim, Dataset, DesiredState, sync
from tests.testproject.models import AdminArea, Country, Region

SAMPLE = Dataset("test.sample", kind="curated", timezone="America/Santiago")

OUT_OF_RANGE = "is out of range: an instant is between the years 1 and 9999, in UTC"
"""What an instant beyond those a timestamp holds is, after its text."""


@pytest.fixture(autouse=True)
def chile_and_nuble(registry: Registry) -> None:
    """Chile, and the Ñuble region, created on 2018-09-06 (local day in America/Santiago)."""
    sync(
        DesiredState(
            SAMPLE,
            claims=[
                Claim("cl", Country, "Chile"),
                Claim("cl.region.nuble", Region, "Ñuble", start="2018-09-06"),
            ],
        )
    )


def test_a_type_reads_its_entities_and_its_subtypes_entities_existing_at_the_instant() -> None:
    before = AdminArea.objects.as_of(datetime(2018, 9, 6, 2, 59, tzinfo=UTC))
    after = AdminArea.objects.as_of(datetime(2018, 9, 6, 3, 0, tzinfo=UTC))

    assert [(type(area), area.key, area.name) for area in before] == [(Country, "cl", "Chile")]
    assert [(type(area), area.key, area.name) for area in after] == [
        (Country, "cl", "Chile"),
        (Region, "cl.region.nuble", "Ñuble"),
    ]


def test_a_subtype_reads_only_its_own_entities() -> None:
    regions = Region.objects.as_of("2019-01-01")

    assert [region.key for region in regions] == ["cl.region.nuble"]


def test_reads_inside_as_of_default_to_its_instant() -> None:
    with combupy.as_of("2018-01-01"):
        then = [area.key for area in AdminArea.objects.all()]
    now = [area.key for area in AdminArea.objects.all()]

    assert then == ["cl"]
    assert now == ["cl", "cl.region.nuble"]


def test_an_entity_type_code_reads_the_same_entities_as_its_class() -> None:
    by_code = entities("admin_area").as_of("2019-01-01")
    by_class = AdminArea.objects.as_of("2019-01-01")

    assert [(type(area), area.key, area.name) for area in by_code] == [
        (Country, "cl", "Chile"),
        (Region, "cl.region.nuble", "Ñuble"),
    ]
    assert list(by_code) == list(by_class)
    assert list(entities("region").filter(key="cl.region.nuble")) == list(
        Region.objects.filter(key="cl.region.nuble")
    )


def test_an_unknown_entity_type_code_reads_nothing_and_says_so() -> None:
    with pytest.raises(LookupError, match=r"^there is no entity type plant$"):
        entities("plant")


def test_an_entity_is_read_by_its_id_whatever_its_type() -> None:
    nuble = Region.objects.as_of("2019-01-01").get(key="cl.region.nuble")

    found = entity(nuble.id, "2019-01-01")

    assert type(found) is Region
    assert (found.id, found.key, found.name) == (nuble.id, "cl.region.nuble", "Ñuble")
    with combupy.as_of("2019-01-01"):
        assert entity(nuble.id) == nuble


@pytest.mark.parametrize("instant", ["0001-01-01T00:00:00+14:00", "9999-12-31T23:00:00-14:00"])
def test_an_instant_beyond_the_years_a_timestamp_holds_is_refused(instant: str) -> None:
    with pytest.raises(
        PeriodError,
        match=f"^{re.escape(repr(instant))} {OUT_OF_RANGE}$",
    ):
        list(entities("admin_area").as_of(instant))


def test_an_entity_read_by_id_must_exist_at_the_instant() -> None:
    nuble = Region.objects.as_of("2019-01-01").get(key="cl.region.nuble")

    with pytest.raises(Region.DoesNotExist, match=r"^no region entity matches id="):
        entity(nuble.id, "2018-01-01")
    with pytest.raises(LookupError, match=r"^there is no entity 0$"):
        entity(0)
    with pytest.raises(LookupError, match=r"^there is no entity 9223372036854775808$"):
        entity(2**63)  # Beyond the ids the database holds.


def test_a_sliced_read_reads_only_the_entities_in_the_slice() -> None:
    areas = entities("admin_area").as_of("2019-01-01").order_by("-key")

    assert [area.key for area in areas[:1]] == ["cl.region.nuble"]
    assert [area.key for area in areas[1:]] == ["cl"]
    assert [area.key for area in areas[1:1]] == []
    assert [area.key for area in areas.filter(key="cl")[:5]] == ["cl"]
