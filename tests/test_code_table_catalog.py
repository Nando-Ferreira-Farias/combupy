"""Declaring code tables and references, checked when the models load; codes migrate as rows."""

from __future__ import annotations

import importlib

import pytest

import combupy
from combupy.catalog import CatalogError
from combupy.cli import main
from combupy.sync import AttributeVersion, Claim, Dataset, DesiredState, sync
from tests.support import Project

TECHNOLOGIES = """
    from combupy import models


    class Technology(models.CodeTable):
        class Meta:
            code = "technology"
            codes = [("solar", "Solar PV"), ("wind", "Wind")]


    class Machine(models.EntityType):
        technology = models.Code(Technology)

        class Meta:
            code = "machine"
"""

TECHNOLOGIES_CHANGED = """
    from combupy import models


    class Technology(models.CodeTable):
        class Meta:
            code = "technology"
            codes = {"solar": "Solar photovoltaic", "hydro": "Hydro"}


    class Machine(models.EntityType):
        technology = models.Code("technology")

        class Meta:
            code = "machine"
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


def test_a_code_table_is_migrated_with_its_codes(
    demo: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    demo.write("demo/models/__init__.py", TECHNOLOGIES)

    before = run(["makemigrations", "--check"], capsys)
    written = run(["makemigrations"], capsys)
    migrated = run(["migrate"], capsys)
    after = run(["makemigrations", "--check"], capsys)

    assert before == (
        1,
        "The catalog has changes that no migration holds (run combupy makemigrations):\n"
        "  add table technology\n"
        "  add table machine\n"
        "  add entity type machine\n"
        "  add code technology: solar\n"
        "  add code technology: wind\n",
    )
    assert (written[0], migrated[0]) == (0, 0)
    assert after == (0, "No changes detected.\n")


def test_adding_renaming_or_removing_a_code_gets_a_migration_that_changes_its_row(
    demo: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    demo.write("demo/models/__init__.py", TECHNOLOGIES)
    assert main(["makemigrations"]) == 0
    demo.write("demo/models/__init__.py", TECHNOLOGIES_CHANGED)
    demo.forget_modules()

    check = run(["makemigrations", "--check"], capsys)
    written = run(["makemigrations", "-m", "hydro"], capsys)
    migrated = run(["migrate"], capsys)
    after = run(["makemigrations", "--check"], capsys)

    assert check == (
        1,
        "The catalog has changes that no migration holds (run combupy makemigrations):\n"
        "  add code technology: hydro\n"
        "  change code technology: solar\n"
        "  remove code technology: wind\n",
    )
    assert (written[0], migrated[0]) == (0, 0)
    assert after == (0, "No changes detected.\n")

    combupy.setup()
    sync(
        DesiredState(
            Dataset("plants", kind="source"),
            claims=[Claim("plant.x", "machine", "Plant X")],
            attributes=[AttributeVersion("plant.x", "machine", {"technology": "hydro"})],
        )
    )
    machine = importlib.import_module("demo.models").Machine
    assert [m.technology for m in machine.objects.all()] == ["hydro"]


def test_code_table_and_reference_mistakes_are_reported_together_when_the_models_load(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    project.write("demo/__init__.py", "")
    project.write(
        "demo/elsewhere.py",
        """
        from combupy import models


        class Fuel(models.CodeTable):
            class Meta:
                code = "fuel"
                codes = [("coal", "Coal")]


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


        class Technology(models.CodeTable):
            class Meta:
                code = "technology"
                codes = [("solar", "Solar PV"), ("solar", "Solar"), "wind", ("hydro", 3)]


        class AlsoTechnology(models.CodeTable):
            class Meta:
                code = "technology"
                codes = [("wind", "Wind")]


        class Unnamed(models.CodeTable):
            class Meta:
                codes = [("x", "X")]


        class Datasets(models.CodeTable):
            class Meta:
                code = "dataset"


        class Notes(models.CodeTable):
            class Meta:
                code = "machine"
                codes = "solar, wind"


        class Machine(models.EntityType):
            technology = models.Code(Technology)
            fuel = models.Code(elsewhere.Fuel)
            grade = models.Code("grade")
            owner = models.Reference(elsewhere.Company)
            site = models.Reference("site")
            entity = models.Reference("machine")
            backs_up = models.Reference("machine")
            backs_up_id = models.Text()

            class Meta:
                code = "machine"
        """,
    )
    monkeypatch.setenv("COMBUPY_MODELS", "demo.models")

    with pytest.raises(CatalogError) as error:
        combupy.setup()

    assert error.value.problems == [
        "demo.models.Machine.entity: its column would be entity_id, which combupy uses itself",
        "demo.models.Machine.backs_up_id: its column would be backs_up_id, which is backs_up's"
        " column",
        "the code table code technology is declared twice: demo.models.Technology and"
        " demo.models.AlsoTechnology",
        "demo.models.Technology: the code solar is declared more than once",
        "demo.models.Technology: a code is a (code, name) pair of strings, not 'wind'",
        "demo.models.Technology: a code is a (code, name) pair of strings, not ('hydro', 3)",
        "demo.models.Unnamed: its Meta has no code",
        "demo.models.Datasets: its codes would go in a table named dataset, one of combupy's own"
        " tables",
        "demo.models.Notes: its codes would go in a table named machine, which holds the"
        " attributes of the entity type machine",
        "demo.models.Notes: its codes are (code, name) pairs or a mapping of names by code, not"
        " 'solar, wind'",
        "demo.models.Machine.fuel: its code table fuel is not in the catalog (demo.elsewhere,"
        " which declares it, is not in MODELS)",
        "demo.models.Machine.grade: there is no code table grade in the catalog",
        "demo.models.Machine.owner: its entity type company is not in the catalog"
        " (demo.elsewhere, which declares it, is not in MODELS)",
        "demo.models.Machine.site: there is no entity type site in the catalog",
    ]
