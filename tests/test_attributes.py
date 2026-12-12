"""Attributes: entity types declare them, datasets state versions of them, and reads resolve them.

The story is site S again: test.sample (priority 0) and test.other (priority 100) disagree about
its capacity. Plain dates are local days in America/Santiago.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from combupy.sync import AttributeVersion, Claim, Dataset, DesiredState, sync
from tests.testproject.models import Site

pytestmark = pytest.mark.usefixtures("registry")

SAMPLE = Dataset("test.sample", kind="curated", timezone="America/Santiago")
OTHER = Dataset("test.other", kind="source", priority=100, timezone="America/Santiago")

SITE_S = Claim("cl.site.s", Site, "Site S", start="2015-03-01")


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
