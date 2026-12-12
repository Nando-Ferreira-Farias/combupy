"""Reading the registry as of an instant: `<EntityType>.objects` and `combupy.as_of`."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

import combupy
from combupy.registry import Registry
from combupy.sync import Claim, Dataset, DesiredState, sync
from tests.testproject.models import AdminArea, Country, Region

SAMPLE = Dataset("test.sample", kind="curated", timezone="America/Santiago")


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
