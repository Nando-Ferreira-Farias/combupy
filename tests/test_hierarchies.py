"""Hierarchies: datasets' edges, the rules every edge follows, and the tree, ancestors and
descendants readers see at T.

The story is Ñuble's split out of Biobío, which made it Chile's 16th region on 2018-09-06 (a
local day in America/Santiago). The commune of Chillán moved that day from the old Ñuble province
of Biobío to the new Diguillín province of Ñuble. cl.curated places the country, Chile, as the
root, and test.sample states everything under it. test.other (priority 100) disagrees with it.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from datetime import UTC, datetime

import pytest

import combupy
from combupy.hierarchies import Ancestor, TreeNode, hierarchy
from combupy.models import EntityType, Hierarchy
from combupy.sync import (
    Claim,
    Close,
    Dataset,
    Delete,
    DesiredState,
    Edge,
    Insert,
    RuleViolationError,
    Violation,
    sync,
)
from tests.testproject.models import (
    AdminArea,
    Commune,
    Country,
    GeoAdmin,
    Machine,
    MachineGroup,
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
SEPTEMBER_6_IN_CHILE = datetime(2018, 9, 6, 3, tzinfo=UTC)
JANUARY_1_2019_IN_CHILE = datetime(2019, 1, 1, 3, tzinfo=UTC)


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


def keys_and_depths(nodes: Sequence[TreeNode | Ancestor]) -> list[tuple[str, int]]:
    return [(node.entity.key, node.depth) for node in nodes]


def parent_of(
    key: str, instant: str, hierarchy: type[Hierarchy] = GeoAdmin
) -> tuple[str | None, str]:
    """The key of the parent readers see for the entity `key` at `instant`, and its dataset."""
    for edge in hierarchy.objects.as_of(instant).edges():
        if edge.child.key == key:
            return (None if edge.parent is None else edge.parent.key), edge.dataset
    raise AssertionError(f"{key} has no edge at {instant}")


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


def test_chillan_changes_province_at_local_midnight_in_chile() -> None:
    sync(chile())
    sync(the_split())

    assert [
        parent_of("cl.commune.chillan", instant)
        for instant in ("2018-09-05T23:59-03:00", "2018-09-06T00:00-03:00", "2018-09-06T00:00Z")
    ] == [
        ("cl.province.nuble", "test.sample"),
        ("cl.province.diguillin", "test.sample"),
        ("cl.province.nuble", "test.sample"),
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


def test_moving_only_an_edges_end_plans_a_close_and_any_other_change_a_delete_and_an_insert() -> (
    None
):
    provinces = [
        Claim("cl.commune.chillan", Commune, "Chillán"),
        Claim("cl.province.nuble", Province, "Ñuble"),
        Claim("cl.province.diguillin", Province, "Diguillín"),
    ]
    nuble = Edge(GeoAdmin, "cl.commune.chillan", "cl.province.nuble")
    sync(DesiredState(SAMPLE, claims=provinces, edges=[nuble]))

    split = sync(
        DesiredState(
            SAMPLE,
            claims=provinces,
            edges=[
                dataclasses.replace(nuble, end=SPLIT),
                Edge(GeoAdmin, "cl.commune.chillan", "cl.province.diguillin", start=SPLIT),
            ],
        )
    )
    later = sync(
        DesiredState(
            SAMPLE,
            claims=provinces,
            edges=[
                dataclasses.replace(nuble, end=SPLIT),
                Edge(GeoAdmin, "cl.commune.chillan", "cl.province.diguillin", start="2019-01-01"),
            ],
        )
    )

    assert split.entries == (
        Close(Edge("geo_admin", "cl.commune.chillan", "cl.province.nuble"), SEPTEMBER_6_IN_CHILE),
        Insert(
            Edge("geo_admin", "cl.commune.chillan", "cl.province.diguillin", SEPTEMBER_6_IN_CHILE)
        ),
    )
    assert later.entries == (
        Delete(
            Edge("geo_admin", "cl.commune.chillan", "cl.province.diguillin", SEPTEMBER_6_IN_CHILE)
        ),
        Insert(
            Edge(
                "geo_admin", "cl.commune.chillan", "cl.province.diguillin", JANUARY_1_2019_IN_CHILE
            )
        ),
    )
    assert [parent_of("cl.commune.chillan", day) for day in ("2018-06-01", "2019-06-01")] == [
        ("cl.province.nuble", "test.sample"),
        ("cl.province.diguillin", "test.sample"),
    ]


def test_a_tree_from_an_entity_holds_it_and_everything_under_it_with_paths_from_it() -> None:
    sync(chile())
    sync(the_split())

    tree = GeoAdmin.objects.as_of("2019-01-01").tree("cl.region.nuble")

    assert [
        (node.entity.key, node.depth, node.parent and node.parent.key, [e.key for e in node.path])
        for node in tree
    ] == [
        ("cl.region.nuble", 0, "cl", ["cl.region.nuble"]),
        (
            "cl.province.diguillin",
            1,
            "cl.region.nuble",
            ["cl.region.nuble", "cl.province.diguillin"],
        ),
        (
            "cl.commune.chillan",
            2,
            "cl.province.diguillin",
            ["cl.region.nuble", "cl.province.diguillin", "cl.commune.chillan"],
        ),
        (
            "cl.site.s",
            3,
            "cl.commune.chillan",
            ["cl.region.nuble", "cl.province.diguillin", "cl.commune.chillan", "cl.site.s"],
        ),
        (
            "cl.site.t",
            3,
            "cl.commune.chillan",
            ["cl.region.nuble", "cl.province.diguillin", "cl.commune.chillan", "cl.site.t"],
        ),
    ]


def test_a_tree_from_an_entity_needs_something_to_place_it_but_not_an_edge_of_its_own() -> None:
    sync(DesiredState(CURATED, claims=[Claim("cl", Country, "Chile")]))
    sync(the_split())

    with combupy.as_of("2019-01-01"):
        chile_itself = next(iter(Country.objects.all()))
        from_roots = GeoAdmin.objects.tree()
        from_chile = GeoAdmin.objects.tree(chile_itself)
        from_nuble_among_sites = SiteComposition.objects.tree("cl.region.nuble")

    assert from_roots == []
    assert keys_and_depths(from_chile)[:3] == [
        ("cl", 0),
        ("cl.region.biobio", 1),
        ("cl.region.nuble", 1),
    ]
    assert from_chile[0].parent is None
    assert from_nuble_among_sites == []


def test_a_tree_from_a_key_that_names_no_entity_is_an_error() -> None:
    with pytest.raises(LookupError, match=r"there is no entity cl\.nowhere"):
        GeoAdmin.objects.tree("cl.nowhere")


SITES = [
    Claim("cl.site.s", Site, "Site S"),
    Claim("cl.site.t", Site, "Site T"),
    Claim("cl.site.u", Site, "Site U"),
]


def test_a_cycle_across_datasets_is_refused_even_where_priority_hides_one_of_its_edges() -> None:
    sync(
        DesiredState(
            SAMPLE,
            claims=SITES,
            edges=[
                Edge(SiteComposition, "cl.site.s", None),
                Edge(SiteComposition, "cl.site.t", "cl.site.s", start="2019-01-01"),
            ],
        )
    )
    s_under_t = Edge(SiteComposition, "cl.site.s", "cl.site.t", start="2019-01-01")

    with pytest.raises(RuleViolationError) as error:
        sync(DesiredState(OTHER, claims=SITES, edges=[s_under_t]))
    sync(
        DesiredState(
            OTHER,
            claims=SITES,
            edges=[dataclasses.replace(s_under_t, start=None, end="2019-01-01")],
        )
    )

    assert [str(violation) for violation in error.value.violations] == [
        "test.other: cl.site.s: placing it under cl.site.t in site_composition in"
        " [2019-01-01T03:00:00+00:00, ∞) makes a cycle, as test.sample places cl.site.t under"
        " cl.site.s in [2019-01-01T03:00:00+00:00, ∞)"
    ]
    assert parent_of("cl.site.s", "2018-01-01", SiteComposition) == (None, "test.sample")


def test_a_loop_of_edges_is_a_cycle_only_if_one_instant_falls_within_all_of_them() -> None:
    sync(
        DesiredState(
            SAMPLE,
            claims=SITES,
            edges=[Edge(SiteComposition, "cl.site.s", "cl.site.t", "2000-01-01", "2010-01-01")],
        )
    )
    sync(
        DesiredState(
            OTHER,
            claims=SITES,
            edges=[Edge(SiteComposition, "cl.site.t", "cl.site.u", "2005-01-01", "2015-01-01")],
        )
    )
    u_under_s = Edge(SiteComposition, "cl.site.u", "cl.site.s", start="2012-01-01")

    sync(DesiredState(CURATED, claims=SITES, edges=[u_under_s]))
    with pytest.raises(RuleViolationError) as error:
        sync(
            DesiredState(
                CURATED, claims=SITES, edges=[dataclasses.replace(u_under_s, start="2008-01-01")]
            )
        )

    assert [str(violation) for violation in error.value.violations] == [
        "cl.curated: cl.site.u: placing it under cl.site.s in site_composition in"
        " [2008-01-01T03:00:00+00:00, ∞) makes a cycle, as test.sample places cl.site.s under"
        " cl.site.t in [2000-01-01T03:00:00+00:00, 2010-01-01T03:00:00+00:00) and test.other"
        " places cl.site.t under cl.site.u in"
        " [2005-01-01T03:00:00+00:00, 2015-01-01T03:00:00+00:00)"
    ]


def test_a_cycle_within_one_dataset_is_reported_once() -> None:
    with pytest.raises(RuleViolationError) as error:
        sync(
            DesiredState(
                SAMPLE,
                claims=SITES,
                edges=[
                    Edge(SiteComposition, "cl.site.s", "cl.site.t"),
                    Edge(SiteComposition, "cl.site.t", "cl.site.s", start="2019-01-01"),
                ],
            )
        )

    assert [str(violation) for violation in error.value.violations] == [
        "test.sample: cl.site.s: placing it under cl.site.t in site_composition in [-∞, ∞)"
        " makes a cycle, as test.sample places cl.site.t under cl.site.s in"
        " [2019-01-01T03:00:00+00:00, ∞)"
    ]


def test_an_entitys_ancestors_run_up_from_its_parent_at_depth_1() -> None:
    sync(chile())
    sync(the_split())

    before_the_split = GeoAdmin.objects.as_of("2017-06-01").ancestors("cl.site.s")
    with combupy.as_of("2019-01-01"):
        after_the_split = GeoAdmin.objects.ancestors("cl.site.s")

    assert keys_and_depths(before_the_split) == [
        ("cl.commune.chillan", 1),
        ("cl.province.nuble", 2),
        ("cl.region.biobio", 3),
        ("cl", 4),
    ]
    assert keys_and_depths(after_the_split) == [
        ("cl.commune.chillan", 1),
        ("cl.province.diguillin", 2),
        ("cl.region.nuble", 3),
        ("cl", 4),
    ]


def test_ancestors_stop_at_depth_100() -> None:
    sites = [f"cl.site.{number:03}" for number in range(102)]
    sync(
        DesiredState(
            SAMPLE,
            claims=[Claim(site, Site, site) for site in sites],
            edges=[
                Edge(SiteComposition, site, parent)
                for site, parent in zip(sites, [None, *sites], strict=False)
            ],
        )
    )

    ancestors = SiteComposition.objects.ancestors("cl.site.101")

    assert (len(ancestors), ancestors[0].entity.key) == (100, "cl.site.100")
    assert (ancestors[-1].entity.key, ancestors[-1].depth) == ("cl.site.001", 100)


def key(entity: EntityType | None) -> str | None:
    return None if entity is None else entity.key


def test_an_entitys_nearest_ancestor_of_a_type_or_a_subtype_of_it_at_any_depth() -> None:
    sync(chile())
    sync(the_split())

    with combupy.as_of("2019-01-01"):
        region_after_the_split = GeoAdmin.objects.ancestor("cl.site.s", Region)
        commune = GeoAdmin.objects.ancestor("cl.site.s", AdminArea)
        country = GeoAdmin.objects.ancestor("cl.site.s", "country")
        no_site = GeoAdmin.objects.ancestor("cl.site.s", Site)
    region_before_the_split = GeoAdmin.objects.as_of("2018-01-01").ancestor("cl.site.s", Region)

    assert [key(region_before_the_split), key(region_after_the_split)] == [
        "cl.region.biobio",
        "cl.region.nuble",
    ]
    assert (type(commune), key(commune)) == (Commune, "cl.commune.chillan")
    assert (key(country), key(no_site)) == ("cl", None)


def test_the_nearest_ancestor_of_a_type_comes_with_its_depth() -> None:
    sync(chile())
    sync(the_split())

    with combupy.as_of("2019-01-01"):
        region = GeoAdmin.objects.nearest_ancestor("cl.site.s", Region)
        commune = GeoAdmin.objects.nearest_ancestor("cl.site.s", "admin_area")
        no_site = GeoAdmin.objects.nearest_ancestor("cl.site.s", Site)
        with pytest.raises(LookupError, match=r"^there is no entity type planet$"):
            GeoAdmin.objects.nearest_ancestor("cl.site.s", "planet")

    assert region is not None
    assert commune is not None
    assert keys_and_depths([region, commune]) == [("cl.region.nuble", 3), ("cl.commune.chillan", 1)]
    assert no_site is None


def test_inserting_a_level_changes_ancestors_depths_but_not_the_nearest_of_a_type() -> None:
    site_s = Claim("cl.site.s", Site, "Site S", start="2015-03-01")
    m1 = Claim("cl.machine.m1", Machine, "Site S machine 1", start="2015-03-01")
    m1_in_s = Edge(SiteComposition, "cl.machine.m1", "cl.site.s", start="2015-03-01")
    s_as_root = Edge(SiteComposition, "cl.site.s", None, start="2015-03-01")

    def m1s_site_and_ancestors() -> tuple[str | None, list[tuple[str, int]]]:
        objects = SiteComposition.objects.as_of("2021-01-01")
        return (
            key(objects.ancestor("cl.machine.m1", Site)),
            keys_and_depths(objects.ancestors("cl.machine.m1")),
        )

    sync(DesiredState(SAMPLE, claims=[site_s, m1], edges=[s_as_root, m1_in_s]))
    before = m1s_site_and_ancestors()
    sync(
        DesiredState(
            SAMPLE,
            claims=[
                site_s,
                m1,
                Claim("cl.group.s1", MachineGroup, "Site S block 1", start="2020-07-01"),
            ],
            edges=[
                s_as_root,
                dataclasses.replace(m1_in_s, end="2020-07-01"),
                Edge(SiteComposition, "cl.group.s1", "cl.site.s", start="2020-07-01"),
                Edge(SiteComposition, "cl.machine.m1", "cl.group.s1", start="2020-07-01"),
            ],
        )
    )

    assert before == ("cl.site.s", [("cl.site.s", 1)])
    assert m1s_site_and_ancestors() == ("cl.site.s", [("cl.group.s1", 1), ("cl.site.s", 2)])


def a_second_source() -> DesiredState:
    """test.other's Pinto in Diguillín, and site S, which it places in Pinto."""
    return DesiredState(
        OTHER,
        claims=[
            Claim("cl.commune.pinto", Commune, "Pinto"),
            Claim("cl.site.s", Site, "S solar park", start="2014-06-01"),
        ],
        edges=[
            Edge(GeoAdmin, "cl.commune.pinto", "cl.province.diguillin", start=SPLIT),
            Edge(GeoAdmin, "cl.site.s", "cl.commune.pinto", start=SPLIT),
        ],
    )


def test_an_entitys_descendants_at_t_with_their_depths_below_it() -> None:
    sync(chile())
    sync(the_split())
    sync(a_second_source())

    under_nuble = GeoAdmin.objects.as_of("2025-01-01").descendants("cl.region.nuble")
    with combupy.as_of("2017-06-01"):
        under_biobio_before_the_split = GeoAdmin.objects.descendants("cl.region.biobio")
    under_biobio_after_the_split = GeoAdmin.objects.as_of("2019-01-01").descendants(
        "cl.region.biobio"
    )

    assert keys_and_depths(under_nuble) == [
        ("cl.province.diguillin", 1),
        ("cl.commune.chillan", 2),
        ("cl.site.s", 3),
        ("cl.site.t", 3),
        ("cl.commune.pinto", 2),
    ]
    assert keys_and_depths(under_biobio_before_the_split) == [
        ("cl.province.nuble", 1),
        ("cl.commune.chillan", 2),
        ("cl.site.s", 3),
    ]
    assert under_biobio_after_the_split == []


def test_ancestors_and_descendants_of_a_key_or_a_type_that_names_nothing_are_errors() -> None:
    sync(chile())

    with pytest.raises(LookupError, match=r"there is no entity cl\.nowhere"):
        GeoAdmin.objects.ancestors("cl.nowhere")
    with pytest.raises(LookupError, match=r"there is no entity cl\.nowhere"):
        GeoAdmin.objects.descendants("cl.nowhere")
    with pytest.raises(LookupError, match=r"there is no entity type planet"):
        GeoAdmin.objects.ancestor("cl", "planet")


def test_a_hierarchy_code_reads_the_same_hierarchy_as_its_class() -> None:
    sync(chile())
    sync(the_split())

    by_code = hierarchy("geo_admin").as_of("2019-01-01")
    by_class = GeoAdmin.objects.as_of("2019-01-01")

    assert keys_and_depths(by_code.tree()) == [
        ("cl", 0),
        ("cl.region.biobio", 1),
        ("cl.region.nuble", 1),
        ("cl.province.diguillin", 2),
        ("cl.commune.chillan", 3),
        ("cl.site.s", 4),
        ("cl.site.t", 4),
    ]
    assert by_code.tree() == by_class.tree()
    assert by_code.edges() == by_class.edges()
    assert by_code.ancestors("cl.site.s") == by_class.ancestors("cl.site.s")
    assert by_code.descendants("cl.region.nuble") == by_class.descendants("cl.region.nuble")
    assert key(by_code.ancestor("cl.site.s", "region")) == "cl.region.nuble"


def test_an_unknown_hierarchy_code_reads_nothing_and_says_so() -> None:
    with pytest.raises(LookupError, match=r"^there is no hierarchy planets$"):
        hierarchy("planets")


def test_the_reads_take_an_entity_by_its_numeric_id_too() -> None:
    sync(chile())
    sync(the_split())
    objects = hierarchy("geo_admin").as_of("2019-01-01")
    site_s = Site.objects.get(key="cl.site.s")
    nuble = Region.objects.as_of("2019-01-01").get(key="cl.region.nuble")

    assert keys_and_depths(objects.ancestors(site_s.id)) == [
        ("cl.commune.chillan", 1),
        ("cl.province.diguillin", 2),
        ("cl.region.nuble", 3),
        ("cl", 4),
    ]
    assert objects.ancestor(site_s.id, "region") == nuble
    assert objects.tree(nuble.id) == objects.tree("cl.region.nuble")
    assert objects.descendants(nuble.id) == objects.descendants("cl.region.nuble")


def test_an_id_that_names_no_entity_is_an_error() -> None:
    objects = hierarchy("geo_admin")

    with pytest.raises(LookupError, match=r"^there is no entity 0$"):
        objects.tree(0)
    with pytest.raises(LookupError, match=r"^there is no entity 0$"):
        objects.ancestors(0)
    with pytest.raises(LookupError, match=r"^there is no entity 0$"):
        objects.ancestor(0, "region")
