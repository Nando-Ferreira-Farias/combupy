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

SITE_S = Claim("cl.site.s", Site, "Site S", start="2015-03-01")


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
