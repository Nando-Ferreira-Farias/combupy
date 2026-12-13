"""Relations: typed, time-bound links between entities, which every dataset states for itself.

Machine m1 supplies a share of its output to site S (`supply`). Readers get every dataset's rows,
each with its dataset: relations have no automatic priority. Plain dates are local days in
America/Santiago.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from combupy.periods import Period
from combupy.sync import Claim, Dataset, DesiredState, RelationVersion, sync
from tests.testproject.models import Machine, Site, Supply

pytestmark = pytest.mark.usefixtures("registry")

SAMPLE = Dataset("test.sample", kind="curated", timezone="America/Santiago")
OTHER = Dataset("test.other", kind="source", priority=100, timezone="America/Santiago")

SITE_S = Claim("cl.site.s", Site, "Site S", start="2015-03-01")
M1 = Claim("cl.machine.m1", Machine, "Machine 1", start="2015-03-01")

MARCH_1_2015_IN_CHILE = datetime(2015, 3, 1, 3, tzinfo=UTC)
JULY_1_2020_IN_CHILE = datetime(2020, 7, 1, 4, tzinfo=UTC)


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
