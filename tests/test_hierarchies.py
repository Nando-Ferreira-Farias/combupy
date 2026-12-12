"""Hierarchies: datasets' edges, the rules every edge follows, and the tree readers see at T.

The story is Ñuble's split out of Biobío, which made it Chile's 16th region on 2018-09-06 (a
local day in America/Santiago). The commune of Chillán moved that day from the old Ñuble province
of Biobío to the new Diguillín province of Ñuble. cl.curated places the country, Chile, as the
root, and test.sample states everything under it.
"""

from __future__ import annotations

import dataclasses

import pytest

from combupy.hierarchies import TreeNode
from combupy.models import Hierarchy
from combupy.sync import Claim, Dataset, DesiredState, Edge, RuleViolationError, Violation, sync
from tests.testproject.models import (
    Commune,
    Country,
    GeoAdmin,
    Machine,
    Province,
    Region,
    Site,
    SiteComposition,
)

pytestmark = pytest.mark.usefixtures("registry")

CURATED = Dataset("cl.curated", kind="curated", timezone="America/Santiago")
SAMPLE = Dataset("test.sample", kind="curated", timezone="America/Santiago")

OTHER = Dataset("test.other", kind="source", priority=100, timezone="America/Santiago")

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


def parent_of(
    key: str, instant: str, hierarchy: type[Hierarchy] = GeoAdmin
) -> tuple[str | None, str]:
    """The key of the parent readers see for the entity `key` at `instant`, and its dataset."""
    for edge in hierarchy.objects.as_of(instant).edges():
        if edge.child.key == key:
            return (None if edge.parent is None else edge.parent.key), edge.dataset
    raise AssertionError(f"{key} has no edge at {instant}")


def site_s_in(dataset: Dataset, commune: str, start: str | None = None) -> DesiredState:
    """`dataset` placing site S in `commune`."""
    return DesiredState(
        dataset,
        claims=[Claim(commune, Commune, commune), Claim("cl.site.s", Site, "Site S")],
        edges=[Edge(GeoAdmin, "cl.site.s", commune, start=start)],
    )


def test_each_childs_edge_comes_from_the_dataset_with_the_lowest_priority_number() -> None:
    sync(site_s_in(SAMPLE, "cl.commune.chillan"))
    other = site_s_in(OTHER, "cl.commune.pinto", start=SPLIT)
    sync(other)
    before = parent_of("cl.site.s", "2019-01-01")

    sync(dataclasses.replace(other, dataset=dataclasses.replace(OTHER, priority=-1)))

    assert before == ("cl.commune.chillan", "test.sample")
    assert parent_of("cl.site.s", "2019-01-01") == ("cl.commune.pinto", "test.other")
    assert parent_of("cl.site.s", "2018-01-01") == ("cl.commune.chillan", "test.sample")


def test_between_datasets_of_equal_priority_the_key_that_sorts_first_by_code_point_wins() -> None:
    sync(site_s_in(Dataset("test.b", kind="curated"), "cl.commune.chillan"))
    sync(site_s_in(Dataset("test.a", kind="curated"), "cl.commune.pinto"))
    a_over_b = parent_of("cl.site.s", "2019-01-01")

    sync(site_s_in(Dataset("test.Z", kind="curated"), "cl.commune.coihueco"))

    assert a_over_b == ("cl.commune.pinto", "test.a")
    assert parent_of("cl.site.s", "2019-01-01") == ("cl.commune.coihueco", "test.Z")


def test_a_winning_root_edge_makes_the_child_a_root_whatever_lower_ranked_datasets_say() -> None:
    sites = [Claim("cl.site.s", Site, "Site S"), Claim("cl.site.t", Site, "Site T")]
    sync(
        DesiredState(
            OTHER,
            claims=sites,
            edges=[
                Edge(SiteComposition, "cl.site.s", None),
                Edge(SiteComposition, "cl.site.t", "cl.site.s"),
            ],
        )
    )
    sync(DesiredState(SAMPLE, claims=sites, edges=[Edge(SiteComposition, "cl.site.t", None)]))

    assert parent_of("cl.site.t", "2019-01-01", SiteComposition) == (None, "test.sample")
    tree = SiteComposition.objects.as_of("2019-01-01").tree()
    assert keys_and_depths(tree) == [("cl.site.s", 0), ("cl.site.t", 0)]


def test_a_dataset_places_a_child_under_one_parent_at_a_time() -> None:
    sync(chile())
    split = the_split()
    second_parent = Edge(
        GeoAdmin, "cl.commune.chillan", "cl.province.diguillin", "2019-01-01", "2020-01-01"
    )

    with pytest.raises(RuleViolationError) as error:
        sync(dataclasses.replace(split, edges=[*split.edges, second_parent]))

    assert [str(violation) for violation in error.value.violations] == [
        "test.sample: cl.commune.chillan: it has two parents at once in geo_admin:"
        " cl.province.diguillin in [2018-09-06T03:00:00+00:00, ∞) and"
        " cl.province.diguillin in [2019-01-01T03:00:00+00:00, 2020-01-01T03:00:00+00:00)"
    ]


def test_an_edge_names_claimed_entities_and_lies_within_their_lifetimes() -> None:
    sync(chile())

    with pytest.raises(RuleViolationError) as error:
        sync(
            DesiredState(
                SAMPLE,
                claims=[
                    Claim("cl.region.nuble", Region, "Ñuble", start=SPLIT),
                    Claim("cl.province.nuble", Province, "Ñuble", end=SPLIT),
                    Claim("cl.province.diguillin", Province, "Diguillín", start=SPLIT),
                    Claim("cl.site.s", Site, "Site S", start="2015-03-01"),
                ],
                edges=[
                    Edge("planets", "cl.region.nuble", "cl", start=SPLIT),
                    Edge(GeoAdmin, "cl.region.nuble", "cl"),
                    Edge(GeoAdmin, "cl.province.diguillin", "cl.region.biobio", start=SPLIT),
                    Edge(GeoAdmin, "cl.commune.chillan", "cl.province.diguillin", start=SPLIT),
                    Edge(GeoAdmin, "cl.province.nuble", "cl.region.nuble", end=SPLIT),
                    Edge(SiteComposition, "cl.site.s", "cl.site.s", start="2015-03-01"),
                ],
            )
        )

    assert [str(violation) for violation in error.value.violations] == [
        "test.sample: cl.region.nuble: there is no hierarchy planets",
        "test.sample: cl.region.nuble: its edge in geo_admin in [-∞, ∞) lies outside its"
        " lifetime [2018-09-06T03:00:00+00:00, ∞)",
        "test.sample: cl.province.diguillin: no dataset claims cl.region.biobio, so it can't be"
        " its parent in geo_admin",
        "test.sample: cl.commune.chillan: no dataset claims it, so it can't have an edge in"
        " geo_admin",
        "test.sample: cl.province.nuble: its edge in geo_admin in"
        " [-∞, 2018-09-06T03:00:00+00:00) lies outside the lifetime"
        " [2018-09-06T03:00:00+00:00, ∞) of its parent cl.region.nuble",
        "test.sample: cl.site.s: it can't be its own parent in site_composition",
    ]
