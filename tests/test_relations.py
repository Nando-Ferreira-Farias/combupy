"""Relations: typed, time-bound links between entities, which every dataset states for itself.

Machine m1 supplies a share of its output to site S (`supply`). Readers get every dataset's rows,
each with its dataset: relations have no automatic priority. Plain dates are local days in
America/Santiago.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

import combupy
from combupy.periods import Period
from combupy.sync import (
    Claim,
    Close,
    Dataset,
    Delete,
    DesiredState,
    Insert,
    RelationVersion,
    sync,
)
from tests.testproject.models import Machine, Site, Supply

pytestmark = pytest.mark.usefixtures("registry")

SAMPLE = Dataset("test.sample", kind="curated", timezone="America/Santiago")
OTHER = Dataset("test.other", kind="source", priority=100, timezone="America/Santiago")

SITE_S = Claim("cl.site.s", Site, "Site S", start="2015-03-01")
M1 = Claim("cl.machine.m1", Machine, "Machine 1", start="2015-03-01")
M2 = Claim("cl.machine.m2", Machine, "Machine 2", start="2015-03-01")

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
