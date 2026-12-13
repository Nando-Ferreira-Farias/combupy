"""Declaring hierarchies and their rules, checked when the models load and migrated as rows."""

from __future__ import annotations

import importlib

import pytest

import combupy
from combupy.catalog import CatalogError
from combupy.cli import main
from combupy.schema import make_migrations, migrate
from combupy.sync import Claim, Dataset, DesiredState, Edge, sync
from tests.support import Project

GEOGRAPHY = """
    from combupy import models


    class AdminArea(models.EntityType):
        class Meta:
            code = "admin_area"
            name = "Administrative area"
            abstract = True


    class Country(AdminArea):
        class Meta:
            code = "country"
            name = "Country"


    class Region(AdminArea):
        class Meta:
            code = "region"
            name = "Region"


    class GeoAdmin(models.Hierarchy):
        class Meta:
            code = "geo_admin"
            name = "Administrative divisions"
            rules = [(None, Country), (Country, Region)]
"""


@pytest.fixture
def demo(project: Project, database: str, monkeypatch: pytest.MonkeyPatch) -> Project:
    """A project made by `startproject demo`, run from its directory, with a registry schema of
    its own."""
    assert main(["startproject", "demo"]) == 0
    monkeypatch.chdir(project.root / "demo")
    return Project(project.root / "demo")


def run(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    capsys.readouterr()
    exit_code = main(argv)
    return exit_code, capsys.readouterr().out


def test_a_hierarchy_and_its_rules_are_migrated_as_catalog_rows(
    demo: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    demo.write("demo/models/__init__.py", GEOGRAPHY)

    before = run(["makemigrations", "--check"], capsys)
    written = run(["makemigrations"], capsys)
    migrated = run(["migrate"], capsys)
    after = run(["makemigrations", "--check"], capsys)

    assert before == (
        1,
        "The catalog has changes that no migration holds (run combupy makemigrations):\n"
        "  add entity type admin_area\n"
        "  add entity type country\n"
        "  add entity type region\n"
        "  add hierarchy geo_admin\n"
        "  add hierarchy rule geo_admin: country as a root\n"
        "  add hierarchy rule geo_admin: region under country\n",
    )
    assert (written[0], migrated[0]) == (0, 0)
    assert after == (0, "No changes detected.\n")


PROVINCES_INSTEAD_OF_REGIONS = """
    from combupy import models


    class AdminArea(models.EntityType):
        class Meta:
            code = "admin_area"
            name = "Administrative area"
            abstract = True


    class Country(AdminArea):
        class Meta:
            code = "country"
            name = "Country"


    class Province(AdminArea):
        class Meta:
            code = "province"
            name = "Province"


    class GeoAdmin(models.Hierarchy):
        class Meta:
            code = "geo_admin"
            name = "Divisiones administrativas"
            description = "Chile's administrative divisions."
            rules = [(None, "country"), ("country", "province")]
"""


def test_a_changed_hierarchy_gets_a_migration_that_drops_rules_before_the_types_they_name(
    demo: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    demo.write("demo/models/__init__.py", GEOGRAPHY)
    assert main(["makemigrations"]) == 0
    demo.write("demo/models/__init__.py", PROVINCES_INSTEAD_OF_REGIONS)
    demo.forget_modules()

    check = run(["makemigrations", "--check"], capsys)
    written = run(["makemigrations", "-m", "provinces"], capsys)
    migrated = run(["migrate"], capsys)
    after = run(["makemigrations", "--check"], capsys)

    assert check == (
        1,
        "The catalog has changes that no migration holds (run combupy makemigrations):\n"
        "  add entity type province\n"
        "  change hierarchy geo_admin\n"
        "  add hierarchy rule geo_admin: province under country\n"
        "  remove hierarchy rule geo_admin: region under country\n"
        "  remove entity type region\n",
    )
    assert (written[0], migrated[0]) == (0, 0)
    assert after == (0, "No changes detected.\n")


def test_hierarchy_mistakes_are_reported_together_when_the_models_load(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    project.write("demo/__init__.py", "")
    project.write(
        "demo/elsewhere.py",
        """
        from combupy import models


        class Grid(models.Hierarchy):
            class Meta:
                code = "grid"
        """,
    )
    project.write(
        "demo/models.py",
        """
        from combupy import models
        from demo import elsewhere


        class Country(models.EntityType):
            class Meta:
                code = "country"


        class GeoAdmin(models.Hierarchy):
            class Meta:
                code = "geo_admin"
                rules = [(None, Country), (Country, "planet"), (None, Country)]


        class Unnamed(models.Hierarchy):
            class Meta:
                name = "No code"


        class AlsoGeoAdmin(models.Hierarchy):
            class Meta:
                code = "geo_admin"


        class OnTheGrid(models.HierarchyRules):
            class Meta:
                hierarchy = elsewhere.Grid
                rules = [(None, Country)]


        class OnNothing(models.HierarchyRules):
            class Meta:
                hierarchy = "nothing"
                rules = [(None, Country)]
        """,
    )
    monkeypatch.setenv("COMBUPY_MODELS", "demo.models")

    with pytest.raises(CatalogError) as error:
        combupy.setup()

    assert error.value.problems == [
        "the hierarchy code geo_admin is declared twice: demo.models.GeoAdmin and"
        " demo.models.AlsoGeoAdmin",
        "demo.models.Unnamed: its Meta has no code",
        "demo.models.GeoAdmin: its rule planet under country names the entity type planet,"
        " which is not in the catalog",
        "demo.models.OnTheGrid: its hierarchy grid is not in the catalog"
        " (demo.elsewhere, which declares it, is not in MODELS)",
        "demo.models.OnNothing: there is no hierarchy nothing in the catalog",
        "the rule country as a root of geo_admin is declared more than once",
    ]


@pytest.mark.usefixtures("database")
def test_a_rule_declared_for_another_modules_hierarchy_is_honoured(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    project.write(
        "geography.py",
        """
        from combupy import models


        class AdminArea(models.EntityType):
            class Meta:
                code = "admin_area"
                abstract = True


        class Commune(AdminArea):
            class Meta:
                code = "commune"


        class GeoAdmin(models.Hierarchy):
            class Meta:
                code = "geo_admin"
                rules = [(None, Commune)]
        """,
    )
    project.write(
        "plants.py",
        """
        from combupy import models

        import geography


        class Plant(models.EntityType):
            class Meta:
                code = "plant"


        class PlantsInAdminAreas(models.HierarchyRules):
            class Meta:
                hierarchy = geography.GeoAdmin
                rules = [(geography.AdminArea, Plant)]
        """,
    )
    monkeypatch.setenv("COMBUPY_MODELS", "geography,plants")
    registry = combupy.setup()
    make_migrations(registry)
    migrate(registry)

    sync(
        DesiredState(
            Dataset("plants", kind="source"),
            claims=[Claim("chillan", "commune", "Chillán"), Claim("plant.x", "plant", "Plant X")],
            edges=[Edge("geo_admin", "chillan", None), Edge("geo_admin", "plant.x", "chillan")],
        )
    )

    geography = importlib.import_module("geography")
    tree = geography.GeoAdmin.objects.tree()
    assert [(node.entity.key, node.depth) for node in tree] == [("chillan", 0), ("plant.x", 1)]
