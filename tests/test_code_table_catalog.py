"""Declaring code tables and references, checked when the models load; codes migrate as rows."""

from __future__ import annotations

import importlib

import pytest

import combupy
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
