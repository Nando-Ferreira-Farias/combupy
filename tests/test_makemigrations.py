"""Writing migrations for the catalog, and checking that the migrations hold all of it."""

from __future__ import annotations

import re

import pytest

from combupy.cli import main
from tests.support import Project

REGIONS = """
    from combupy import models


    class AdminArea(models.EntityType):
        class Meta:
            code = "admin_area"
            name = "Administrative area"
            abstract = True


    class Region(AdminArea):
        class Meta:
            code = "region"
            name = "Region"
"""

REGIONS_AND_PROVINCES = """
    from combupy import models


    class AdminArea(models.EntityType):
        class Meta:
            code = "admin_area"
            name = "Administrative area"
            abstract = True


    class Region(AdminArea):
        class Meta:
            code = "region"
            name = "Región"


    class Province(AdminArea):
        class Meta:
            code = "province"
            name = "Province"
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


def test_makemigrations_check_fails_until_a_migration_holds_the_catalog(
    demo: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    demo.write("demo/models/__init__.py", REGIONS)

    before = run(["makemigrations", "--check"], capsys)
    written = run(["makemigrations"], capsys)
    after = run(["makemigrations", "--check"], capsys)

    assert before == (
        1,
        "The catalog has changes that no migration holds (run combupy makemigrations):\n"
        "  add entity type admin_area\n"
        "  add entity type region\n",
    )
    assert written[0] == 0
    assert re.fullmatch(r"Wrote migrations/\w+_initial\.py\n", written[1])
    assert after == (0, "No changes detected.\n")


def test_each_catalog_change_gets_a_migration_that_migrate_applies_after_the_core(
    demo: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    demo.write("demo/models/__init__.py", REGIONS)
    assert main(["makemigrations"]) == 0
    demo.write("demo/models/__init__.py", REGIONS_AND_PROVINCES)
    demo.forget_modules()

    check = run(["makemigrations", "--check"], capsys)
    written = run(["makemigrations", "-m", "provinces"], capsys)
    migrated = run(["migrate"], capsys)
    after = run(["makemigrations", "--check"], capsys)

    assert check == (
        1,
        "The catalog has changes that no migration holds (run combupy makemigrations):\n"
        "  add entity type province\n"
        "  change entity type region\n",
    )
    assert written[0] == 0
    assert re.fullmatch(r"Wrote migrations/\w+_provinces\.py\n", written[1])
    assert migrated[0] == 0
    assert re.fullmatch(
        r"Applied combupy_0001: the registry's core tables\n"
        r"Applied \w+: initial\n"
        r"Applied \w+: provinces\n",
        migrated[1],
    )
    assert after == (0, "No changes detected.\n")


def test_makemigrations_writes_nothing_when_the_catalog_has_not_changed(
    demo: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    demo.write("demo/models/__init__.py", REGIONS)
    assert main(["makemigrations"]) == 0

    again = run(["makemigrations"], capsys)

    assert again == (0, "No changes detected.\n")
    assert len(list((demo.root / "migrations").glob("*.py"))) == 1
