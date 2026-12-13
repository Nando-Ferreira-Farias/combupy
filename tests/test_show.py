"""`combupy show`: an entity's claims and every dataset's attribute versions, edges and aliases,
with the ones readers see at the as-of instant marked.

The story is site S, which two datasets claim. test.sample (priority 0) has it from 2015-03-01,
and test.other (priority 100) from 2014-06-01, so test.other's versions are the ones readers see
until test.sample's start on 2015-03-01. Plain dates are local days in America/Santiago, the
project's time zone.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

import pytest

import combupy
from combupy.cli import main
from combupy.entity_facts import entity_facts
from combupy.registry import Registry
from combupy.sync import Alias, AttributeVersion, Claim, Dataset, DesiredState, Edge, sync
from tests.support import Project
from tests.testproject.models import Commune, GeoAdmin, Site, SiteComposition

SAMPLE = Dataset("test.sample", kind="curated", timezone="America/Santiago")
OTHER = Dataset("test.other", kind="source", priority=100, timezone="America/Santiago")


@pytest.fixture
def demo(project: Project, registry: Registry, monkeypatch: pytest.MonkeyPatch) -> Project:
    """A project made by `startproject demo`, run from its directory, on the test project's
    registry, with plain dates read in America/Santiago."""
    assert main(["startproject", "demo"]) == 0
    monkeypatch.chdir(project.root / "demo")
    monkeypatch.setenv("COMBUPY_TIME_ZONE", "America/Santiago")
    return Project(project.root / "demo")


def site(capacity_mw: int, start: str, end: str | None = None) -> AttributeVersion:
    """A version of site S's site attributes."""
    values = {"capacity_mw": Decimal(capacity_mw), "status": "operating"}
    return AttributeVersion("cl.site.s", Site, values, start, end)


@pytest.fixture
def site_s(demo: Project) -> None:
    """Site S, as test.sample and test.other state it."""
    sync(
        DesiredState(
            SAMPLE,
            claims=[
                Claim("cl.site.s", Site, "Site S", start="2015-03-01"),
                Claim("cl.commune.chillan", Commune, "Chillán"),
            ],
            attributes=[site(100, "2015-03-01", "2020-07-01"), site(130, "2020-07-01")],
            edges=[
                Edge(GeoAdmin, "cl.site.s", "cl.commune.chillan", start="2015-03-01"),
                Edge(SiteComposition, "cl.site.s", None, start="2015-03-01"),
            ],
            aliases=[Alias("cl.site.s", "cl.cen", "101", start="2015-03-01")],
        )
    )
    sync(
        DesiredState(
            OTHER,
            claims=[
                Claim("cl.site.s", Site, "S solar park", start="2014-06-01"),
                Claim("cl.commune.pinto", Commune, "Pinto"),
            ],
            attributes=[site(95, "2014-06-01")],
            edges=[Edge(GeoAdmin, "cl.site.s", "cl.commune.pinto", start="2014-06-01")],
            aliases=[Alias("cl.site.s", "cl.cen", "S1", "2014-06-01", "2015-03-01")],
        )
    )


def run(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    capsys.readouterr()
    exit_code = main(argv)
    captured = capsys.readouterr()
    return exit_code, captured.out, captured.err


def show_json(argv: list[str], capsys: pytest.CaptureFixture[str]) -> Any:
    exit_code, out, err = run(["show", *argv, "--json"], capsys)
    assert (exit_code, err) == (0, "")
    return json.loads(out)


@pytest.mark.usefixtures("demo")
def test_show_exits_1_naming_a_key_that_names_no_entity(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code, out, err = run(["show", "cl.site.nowhere"], capsys)

    assert (exit_code, out) == (1, "")
    assert err == "combupy: error: there is no entity cl.site.nowhere\n"


@pytest.mark.usefixtures("site_s")
def test_show_json_gives_the_entity_and_marks_the_claim_that_names_it(
    capsys: pytest.CaptureFixture[str],
) -> None:
    shown = show_json(["cl.site.s", "--as-of", "2019-01-01"], capsys)

    entity = ("key", "type", "name", "lifetime", "as_of", "exists")
    assert {name: shown[name] for name in entity} == {
        "key": "cl.site.s",
        "type": "site",
        "name": "Site S",
        "lifetime": {"from": "2014-06-01T00:00:00-04:00", "to": None},
        "as_of": "2019-01-01T00:00:00-03:00",
        "exists": True,
    }
    assert shown["claims"] == [
        {
            "dataset": "test.sample",
            "priority": 0,
            "seen": True,
            "key": "cl.site.s",
            "type": "site",
            "name": "Site S",
            "valid": {"from": "2015-03-01T00:00:00-03:00", "to": None},
        },
        {
            "dataset": "test.other",
            "priority": 100,
            "seen": False,
            "key": "cl.site.s",
            "type": "site",
            "name": "S solar park",
            "valid": {"from": "2014-06-01T00:00:00-04:00", "to": None},
        },
    ]


@pytest.mark.usefixtures("site_s")
def test_show_json_marks_the_attribute_version_readers_see_on_either_side_of_a_change(
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = show_json(["cl.site.s", "--as-of", "2015-01-01"], capsys)
    after = show_json(["cl.site.s", "--as-of", "2019-01-01"], capsys)

    def marks(shown: Any) -> list[tuple[str, str, bool]]:
        return [
            (version["dataset"], version["attributes"]["capacity_mw"], version["seen"])
            for version in shown["attributes"]
        ]

    assert marks(before) == [
        ("test.other", "95", True),
        ("test.sample", "100", False),
        ("test.sample", "130", False),
    ]
    assert marks(after) == [
        ("test.other", "95", False),
        ("test.sample", "100", True),
        ("test.sample", "130", False),
    ]
    assert after["attributes"][1] == {
        "dataset": "test.sample",
        "priority": 0,
        "seen": True,
        "key": "cl.site.s",
        "type": "site",
        "attributes": {"capacity_mw": "100", "status": "operating"},
        "valid": {"from": "2015-03-01T00:00:00-03:00", "to": "2020-07-01T00:00:00-04:00"},
    }
    assert [claim["seen"] for claim in before["claims"]] == [True, False]


@pytest.mark.usefixtures("site_s")
def test_show_json_marks_each_hierarchys_edge_readers_see_on_either_side_of_a_change(
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = show_json(["cl.site.s", "--as-of", "2015-01-01"], capsys)
    after = show_json(["cl.site.s", "--as-of", "2019-01-01"], capsys)

    def marks(shown: Any) -> list[tuple[str, str, str | None, bool]]:
        return [
            (edge["hierarchy"], edge["dataset"], edge["parent"], edge["seen"])
            for edge in shown["edges"]
        ]

    assert marks(before) == [
        ("geo_admin", "test.other", "cl.commune.pinto", True),
        ("geo_admin", "test.sample", "cl.commune.chillan", False),
        ("site_composition", "test.sample", None, False),
    ]
    assert marks(after) == [
        ("geo_admin", "test.other", "cl.commune.pinto", False),
        ("geo_admin", "test.sample", "cl.commune.chillan", True),
        ("site_composition", "test.sample", None, True),
    ]
    assert after["edges"][1] == {
        "dataset": "test.sample",
        "priority": 0,
        "seen": True,
        "hierarchy": "geo_admin",
        "child": "cl.site.s",
        "parent": "cl.commune.chillan",
        "valid": {"from": "2015-03-01T00:00:00-03:00", "to": None},
    }


@pytest.mark.usefixtures("site_s")
def test_show_json_marks_the_aliases_in_force_at_the_instant(
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = show_json(["cl.site.s", "--as-of", "2015-01-01"], capsys)
    after = show_json(["cl.site.s", "--as-of", "2019-01-01"], capsys)

    def marks(shown: Any) -> list[tuple[str, str, str, bool]]:
        return [
            (alias["scheme"], alias["code"], alias["dataset"], alias["seen"])
            for alias in shown["aliases"]
        ]

    assert marks(before) == [
        ("cl.cen", "101", "test.sample", False),
        ("cl.cen", "S1", "test.other", True),
    ]
    assert marks(after) == [
        ("cl.cen", "101", "test.sample", True),
        ("cl.cen", "S1", "test.other", False),
    ]
    assert before["aliases"][1] == {
        "dataset": "test.other",
        "priority": 100,
        "seen": True,
        "key": "cl.site.s",
        "scheme": "cl.cen",
        "code": "S1",
        "valid": {"from": "2014-06-01T00:00:00-04:00", "to": "2015-03-01T00:00:00-03:00"},
    }


@pytest.mark.usefixtures("site_s")
def test_show_json_marks_nothing_before_the_entity_exists(
    capsys: pytest.CaptureFixture[str],
) -> None:
    shown = show_json(["cl.site.s", "--as-of", "2014-01-01"], capsys)

    assert shown["exists"] is False
    assert [
        (kind, version["dataset"])
        for kind in ("claims", "attributes", "edges", "aliases")
        for version in shown[kind]
        if version["seen"]
    ] == []
    assert len(shown["claims"]) == 2


@pytest.mark.usefixtures("site_s")
def test_show_exits_2_naming_an_as_of_instant_it_cannot_read(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code, out, err = run(["show", "cl.site.s", "--as-of", "last year"], capsys)

    assert (exit_code, out) == (2, "")
    assert err == "combupy: error: --as-of: 'last year' is not a date or an ISO timestamp\n"


@pytest.mark.usefixtures("site_s")
def test_show_lists_every_datasets_versions_and_stars_the_ones_readers_see(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code, out, err = run(["show", "cl.site.s", "--as-of", "2019-01-01"], capsys)

    assert (exit_code, err) == (0, "")
    assert out == (
        "cl.site.s: Site S (site), lifetime [2014-06-01, ∞)\n"
        "As of 2019-01-01, readers see the versions marked *.\n"
        "\n"
        "claims:\n"
        "  * [2015-03-01, ∞)  Site S  [test.sample, priority 0]\n"
        "    [2014-06-01, ∞)  S solar park  [test.other, priority 100]\n"
        "\n"
        "attributes:\n"
        "    [2014-06-01, ∞)  site: capacity_mw=95 status=operating  [test.other, priority 100]\n"
        "  * [2015-03-01, 2020-07-01)  site: capacity_mw=100 status=operating"
        "  [test.sample, priority 0]\n"
        "    [2020-07-01, ∞)  site: capacity_mw=130 status=operating  [test.sample, priority 0]\n"
        "\n"
        "edges:\n"
        "    [2014-06-01, ∞)  geo_admin: under cl.commune.pinto  [test.other, priority 100]\n"
        "  * [2015-03-01, ∞)  geo_admin: under cl.commune.chillan  [test.sample, priority 0]\n"
        "  * [2015-03-01, ∞)  site_composition: a root  [test.sample, priority 0]\n"
        "\n"
        "aliases:\n"
        "  * [2015-03-01, ∞)  cl.cen 101  [test.sample, priority 0]\n"
        "    [2014-06-01, 2015-03-01)  cl.cen S1  [test.other, priority 100]\n"
    )


@pytest.mark.usefixtures("demo")
def test_show_says_when_the_entity_does_not_exist_at_the_instant_or_has_no_facts_of_a_kind(
    capsys: pytest.CaptureFixture[str],
) -> None:
    sync(
        DesiredState(SAMPLE, claims=[Claim("cl.commune.chillan", Commune, "Chillán", "2000-01-01")])
    )

    exit_code, out, err = run(["show", "cl.commune.chillan", "--as-of", "1999-06-30T12:00"], capsys)

    assert (exit_code, err) == (0, "")
    assert out == (
        "cl.commune.chillan: Chillán (commune), lifetime [2000-01-01, ∞)\n"
        "As of 1999-06-30T12:00:00-04:00, it does not exist, so readers see none of its facts.\n"
        "\n"
        "claims:\n"
        "    [2000-01-01, ∞)  Chillán  [test.sample, priority 0]\n"
        "\n"
        "attributes: none\n"
        "\n"
        "edges: none\n"
        "\n"
        "aliases: none\n"
    )


@pytest.mark.usefixtures("site_s")
def test_show_looks_at_now_without_as_of(capsys: pytest.CaptureFixture[str]) -> None:
    shown = show_json(["cl.site.s"], capsys)

    assert [
        (version["attributes"]["capacity_mw"], version["seen"]) for version in shown["attributes"]
    ] == [
        ("95", False),
        ("100", False),
        ("130", True),
    ]


@pytest.mark.usefixtures("site_s")
def test_the_read_model_behind_show_looks_at_the_innermost_as_of_instant() -> None:
    with combupy.as_of("2015-01-01"):
        facts = entity_facts("cl.site.s")

    assert [(stated.dataset.key, stated.seen) for stated in facts.attributes] == [
        ("test.other", True),
        ("test.sample", False),
        ("test.sample", False),
    ]
    assert [(stated.version.parent, stated.seen) for stated in facts.edges] == [
        ("cl.commune.pinto", True),
        ("cl.commune.chillan", False),
        (None, False),
    ]
