"""Hierarchies: datasets' edges, the rules every edge follows, and the tree readers see at T.

The story is Ñuble's split out of Biobío, which made it Chile's 16th region on 2018-09-06 (a
local day in America/Santiago). The commune of Chillán moved that day from the old Ñuble province
of Biobío to the new Diguillín province of Ñuble. cl.curated places the country, Chile, as the
root, and test.sample states everything under it.
"""

from __future__ import annotations

import pytest

from combupy.hierarchies import TreeNode
from combupy.sync import Claim, Dataset, DesiredState, Edge, RuleViolationError, Violation, sync
from tests.testproject.models import (
    Commune,
    Country,
    GeoAdmin,
    Machine,
    Province,
    Region,
    Site,
)

pytestmark = pytest.mark.usefixtures("registry")

CURATED = Dataset("cl.curated", kind="curated", timezone="America/Santiago")
SAMPLE = Dataset("test.sample", kind="curated", timezone="America/Santiago")

SPLIT = "2018-09-06"


def chile() -> DesiredState:
    return DesiredState(
        CURATED, claims=[Claim("cl", Country, "Chile")], edges=[Edge(GeoAdmin, "cl", None)]
    )


def the_split() -> DesiredState:
    """test.sample's areas and sites around the split."""
    return DesiredState(
        SAMPLE,
        claims=[
            Claim("cl.region.biobio", Region, "Biobío"),
            Claim("cl.region.nuble", Region, "Ñuble", start=SPLIT),
            Claim("cl.province.nuble", Province, "Ñuble", end=SPLIT),
            Claim("cl.province.diguillin", Province, "Diguillín", start=SPLIT),
            Claim("cl.commune.chillan", Commune, "Chillán"),
            Claim("cl.site.s", Site, "Site S", start="2015-03-01"),
            Claim("cl.site.t", Site, "Site T", start="2018-01-01"),
        ],
        edges=[
            Edge(GeoAdmin, "cl.region.biobio", "cl"),
            Edge(GeoAdmin, "cl.region.nuble", "cl", start=SPLIT),
            Edge(GeoAdmin, "cl.province.nuble", "cl.region.biobio", end=SPLIT),
            Edge(GeoAdmin, "cl.province.diguillin", "cl.region.nuble", start=SPLIT),
            Edge(GeoAdmin, "cl.commune.chillan", "cl.province.nuble", end=SPLIT),
            Edge(GeoAdmin, "cl.commune.chillan", "cl.province.diguillin", start=SPLIT),
            Edge(GeoAdmin, "cl.site.s", "cl.commune.chillan", start="2015-03-01"),
            Edge(GeoAdmin, "cl.site.t", "cl.commune.chillan", start="2018-01-01"),
        ],
    )


def keys_and_depths(nodes: list[TreeNode]) -> list[tuple[str, int]]:
    return [(node.entity.key, node.depth) for node in nodes]


def test_the_tree_shows_nuble_split_out_of_biobio_on_2018_09_06() -> None:
    sync(chile())
    sync(the_split())

    assert keys_and_depths(GeoAdmin.objects.as_of("2017-06-01").tree()) == [
        ("cl", 0),
        ("cl.region.biobio", 1),
        ("cl.province.nuble", 2),
        ("cl.commune.chillan", 3),
        ("cl.site.s", 4),
    ]
    assert keys_and_depths(GeoAdmin.objects.as_of("2018-06-01").tree()) == [
        ("cl", 0),
        ("cl.region.biobio", 1),
        ("cl.province.nuble", 2),
        ("cl.commune.chillan", 3),
        ("cl.site.s", 4),
        ("cl.site.t", 4),
    ]
    assert keys_and_depths(GeoAdmin.objects.as_of("2019-01-01").tree()) == [
        ("cl", 0),
        ("cl.region.biobio", 1),
        ("cl.region.nuble", 1),
        ("cl.province.diguillin", 2),
        ("cl.commune.chillan", 3),
        ("cl.site.s", 4),
        ("cl.site.t", 4),
    ]


def test_an_edge_follows_its_hierarchys_rules_and_only_root_types_may_be_roots() -> None:
    sync(chile())

    with pytest.raises(RuleViolationError) as error:
        sync(
            DesiredState(
                SAMPLE,
                claims=[
                    Claim("cl.commune.chillan", Commune, "Chillán"),
                    Claim("cl.commune.pinto", Commune, "Pinto"),
                ],
                edges=[
                    Edge(GeoAdmin, "cl.commune.chillan", "cl"),
                    Edge(GeoAdmin, "cl.commune.pinto", None),
                ],
            )
        )

    assert error.value.violations == [
        Violation(
            "test.sample",
            "cl.commune.chillan: geo_admin does not allow a commune under a country (cl)",
        ),
        Violation("test.sample", "cl.commune.pinto: geo_admin does not allow a commune as a root"),
    ]


def test_a_rule_that_names_a_type_holds_for_its_subtypes() -> None:
    chillan = Claim("cl.commune.chillan", Commune, "Chillán")
    machine = Claim("cl.machine.m1", Machine, "Site S machine 1", start="2015-03-01")

    sync(
        DesiredState(
            SAMPLE,
            claims=[chillan, machine],
            edges=[Edge(GeoAdmin, "cl.machine.m1", "cl.commune.chillan", start="2015-03-01")],
        )
    )

    edges = GeoAdmin.objects.as_of("2019-01-01").edges()
    assert [(type(e.child), type(e.parent), e.dataset) for e in edges] == [
        (Machine, Commune, "test.sample")
    ]
