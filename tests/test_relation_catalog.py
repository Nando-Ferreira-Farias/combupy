"""Declaring relations, checked when the models load; each relation migrates as a table."""

from __future__ import annotations

import importlib

import pytest

import combupy
from combupy.catalog import CatalogError
from combupy.cli import main
from combupy.sync import Claim, Dataset, DesiredState, RelationVersion, sync
from tests.support import Project

LINES = """
    from combupy import models


    class Voltage(models.CodeTable):
        class Meta:
            code = "voltage"
            codes = [("hv", "High voltage"), ("mv", "Medium voltage")]


    class Substation(models.EntityType):
        class Meta:
            code = "substation"


    class Line(models.Relation):
        \"\"\"A power line between two substations.\"\"\"

        a_end = models.Reference(Substation)
        b_end = models.Reference("substation")
        voltage = models.Code(Voltage)
        length_km = models.Float(null=True)

        class Meta:
            code = "line"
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


def test_a_relation_is_migrated_as_a_table_and_syncs_its_typed_columns(
    demo: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    demo.write("demo/models/__init__.py", LINES)

    before = run(["makemigrations", "--check"], capsys)
    written = run(["makemigrations"], capsys)
    migrated = run(["migrate"], capsys)
    after = run(["makemigrations", "--check"], capsys)

    assert before == (
        1,
        "The catalog has changes that no migration holds (run combupy makemigrations):\n"
        "  add table voltage\n"
        "  add table line\n"
        "  add entity type substation\n"
        "  add code voltage: hv\n"
        "  add code voltage: mv\n",
    )
    assert (written[0], migrated[0]) == (0, 0)
    assert after == (0, "No changes detected.\n")

    combupy.setup()
    desired = DesiredState(
        Dataset("grid", kind="source"),
        claims=[Claim("ss.a", "substation", "A"), Claim("ss.b", "substation", "B")],
        relations=[
            RelationVersion(
                "line", {"a_end": "ss.a", "b_end": "ss.b"}, {"voltage": "hv", "length_km": "12.5"}
            )
        ],
    )
    sync(desired)
    line = importlib.import_module("demo.models").Line

    assert [(r.a_end, r.b_end, r.voltage, r.length_km) for r in line.objects.all()] == [
        ("ss.a", "ss.b", "hv", 12.5)
    ]
    assert sync(desired).entries == ()


def test_relation_mistakes_are_reported_together_when_the_models_load(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    project.write("demo/__init__.py", "")
    project.write(
        "demo/elsewhere.py",
        """
        from combupy import models


        class Company(models.EntityType):
            class Meta:
                code = "company"
        """,
    )
    project.write(
        "demo/models.py",
        """
        from combupy import models
        from demo import elsewhere


        class Fuel(models.CodeTable):
            class Meta:
                code = "fuel"
                codes = [("coal", "Coal")]


        class Plant(models.EntityType):
            capacity_mw = models.Numeric(null=True)

            class Meta:
                code = "plant"


        class Ownership(models.Relation):
            owner = models.Reference(elsewhere.Company)
            plant = models.Reference(Plant, null=True)
            share = models.Numeric()
            dataset = models.Text()
            plant_id = models.Text()
            grade = models.Code("grade")
            site = models.Reference("site")

            class Meta:
                code = "ownership"


        class AlsoOwnership(models.Relation):
            plant = models.Reference(Plant)

            class Meta:
                code = "ownership"


        class Unnamed(models.Relation):
            plant = models.Reference(Plant)


        class Entities(models.Relation):
            plant = models.Reference(Plant)

            class Meta:
                code = "entity"


        class Plants(models.Relation):
            plant = models.Reference(Plant)

            class Meta:
                code = "plant"


        class Fuels(models.Relation):
            plant = models.Reference(Plant)

            class Meta:
                code = "fuel"


        class Output(models.Relation):
            mwh = models.Numeric()

            class Meta:
                code = "output"
        """,
    )
    monkeypatch.setenv("COMBUPY_MODELS", "demo.models")

    with pytest.raises(CatalogError) as error:
        combupy.setup()

    assert error.value.problems == [
        "the relation code ownership is declared twice: demo.models.Ownership and"
        " demo.models.AlsoOwnership",
        "demo.models.Ownership.plant: an entity column identifies a version, so it can't be null",
        "demo.models.Ownership.dataset: combupy uses the name dataset itself, so a relation's"
        " column can't have it",
        "demo.models.Ownership.plant_id: its column would be plant_id, which is plant's column",
        "demo.models.Ownership.owner: its entity type company is not in the catalog"
        " (demo.elsewhere, which declares it, is not in MODELS)",
        "demo.models.Ownership.grade: there is no code table grade in the catalog",
        "demo.models.Ownership.site: there is no entity type site in the catalog",
        "demo.models.Unnamed: its Meta has no code",
        "demo.models.Entities: its versions would go in a table named entity, one of combupy's"
        " own tables",
        "demo.models.Plants: its versions would go in a table named plant, which holds the"
        " attributes of the entity type plant",
        "demo.models.Fuels: its versions would go in a table named fuel, which holds the codes"
        " of the code table fuel",
        "demo.models.Output: a relation links entities, so it needs an entity column (a Reference)",
    ]
