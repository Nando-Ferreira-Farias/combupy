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


SITES = """
    from combupy import models


    class Site(models.EntityType):
        capacity_mw = models.Numeric(null=True)
        status = models.Text()

        class Meta:
            code = "site"
            name = "Site"
"""


def test_makemigrations_check_finds_an_exclusion_constraint_that_no_migration_holds(
    demo: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    demo.write("demo/models/__init__.py", SITES)
    assert main(["makemigrations"]) == 0
    [initial] = (demo.root / "migrations").glob("*.py")
    without_constraint, removed = re.subn(
        r"\n *postgresql\.ExcludeConstraint\([^\n]*name='ex_site'\),", "", initial.read_text()
    )
    assert removed == 1
    initial.write_text(without_constraint)

    check = run(["makemigrations", "--check"], capsys)
    written = run(["makemigrations", "-m", "constraints"], capsys)
    after = run(["makemigrations", "--check"], capsys)

    assert check == (
        1,
        "The catalog has changes that no migration holds (run combupy makemigrations):\n"
        "  add exclusion constraint ex_site on site\n",
    )
    assert written[0] == 0
    assert after == (0, "No changes detected.\n")
    assert main(["migrate"]) == 0


def test_makemigrations_check_finds_an_exclusion_constraint_that_the_catalog_lacks(
    demo: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    demo.write("demo/models/__init__.py", SITES)
    assert main(["makemigrations"]) == 0
    [initial] = (demo.root / "migrations").glob("*.py")
    extra = (
        "\n    op.create_exclude_constraint("
        '"ex_site_status", "site", ("status", "="), ("valid", "&&"), using="gist")\n'
    )
    initial.write_text(
        initial.read_text().replace("\n\n\ndef downgrade", extra + "\n\ndef downgrade")
    )

    check = run(["makemigrations", "--check"], capsys)
    written = run(["makemigrations", "-m", "constraints"], capsys)
    after = run(["makemigrations", "--check"], capsys)

    assert check == (
        1,
        "The catalog has changes that no migration holds (run combupy makemigrations):\n"
        "  remove exclusion constraint ex_site_status on site\n",
    )
    assert written[0] == 0
    assert after == (0, "No changes detected.\n")
    assert main(["migrate"]) == 0
