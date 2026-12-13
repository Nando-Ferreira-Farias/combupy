"""Migrating a database: combupy's core migrations, then the project's, up to a target if given."""

from __future__ import annotations

import re

import pytest

from combupy.cli import main
from tests.support import Project, run

REGIONS = """
    from combupy import models


    class Region(models.EntityType):
        class Meta:
            code = "region"
            name = "Region"
"""

REGIONS_AND_PROVINCES = (
    REGIONS
    + """

    class Province(models.EntityType):
        class Meta:
            code = "province"
            name = "Province"
"""
)

CORE = "Applied combupy_0001: the registry's core tables\n"


@pytest.mark.usefixtures("fresh_database")
def test_migrate_prepares_a_fresh_database_and_then_has_nothing_left_to_do(
    project: Project, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["startproject", "demo"]) == 0
    monkeypatch.chdir(project.root / "demo")
    capsys.readouterr()

    first = main(["migrate"])
    first_output = capsys.readouterr().out
    second = main(["migrate"])
    second_output = capsys.readouterr().out

    assert (first, second) == (0, 0)
    assert first_output == CORE
    assert second_output == "No migrations to apply.\n"


@pytest.fixture
def two_migrations(plain_project: Project, capsys: pytest.CaptureFixture[str]) -> tuple[str, str]:
    """The revisions of the project's two migrations, `regions` then `provinces`, neither applied
    yet."""
    revisions = []
    for models, message in [(REGIONS, "regions"), (REGIONS_AND_PROVINCES, "provinces")]:
        plain_project.write("demo/models/__init__.py", models)
        plain_project.forget_modules()
        exit_code, out, _ = run(["makemigrations", "-m", message], capsys)
        assert exit_code == 0
        written = re.fullmatch(rf"Wrote migrations/(\w+)_{message}\.py\n", out)
        assert written is not None
        revisions.append(written[1])
    regions, provinces = revisions
    return regions, provinces


def test_migrate_to_a_project_migration_unapplies_the_migrations_after_it(
    two_migrations: tuple[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    regions, provinces = two_migrations
    assert main(["migrate"]) == 0

    back = run(["migrate", regions], capsys)
    again = run(["migrate"], capsys)

    assert back == (0, f"Unapplied {provinces}: provinces\n", "")
    assert again == (0, f"Applied {provinces}: provinces\n", "")


def test_migrate_to_a_migration_not_applied_yet_applies_the_migrations_up_to_it(
    two_migrations: tuple[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    regions, provinces = two_migrations

    first = run(["migrate", regions[:6]], capsys)
    rest = run(["migrate"], capsys)

    assert first == (0, f"{CORE}Applied {regions}: regions\n", "")
    assert rest == (0, f"Applied {provinces}: provinces\n", "")


def test_migrate_zero_unapplies_every_project_migration_but_keeps_combupy_s_own(
    two_migrations: tuple[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    regions, provinces = two_migrations
    assert main(["migrate"]) == 0

    zero = run(["migrate", "zero"], capsys)
    zero_again = run(["migrate", "zero"], capsys)
    again = run(["migrate"], capsys)

    assert zero == (0, f"Unapplied {provinces}: provinces\nUnapplied {regions}: regions\n", "")
    assert zero_again == (0, "No migrations to apply.\n", "")
    assert again == (0, f"Applied {regions}: regions\nApplied {provinces}: provinces\n", "")


def test_migrate_to_the_migration_already_last_applied_changes_nothing(
    two_migrations: tuple[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    _, provinces = two_migrations
    assert main(["migrate"]) == 0

    assert run(["migrate", provinces], capsys) == (0, "No migrations to apply.\n", "")


@pytest.mark.parametrize("target", ["nothing", "combupy_0001"])
def test_migrate_refuses_a_target_that_is_no_project_migration(
    two_migrations: tuple[str, str], capsys: pytest.CaptureFixture[str], target: str
) -> None:
    result = run(["migrate", target], capsys)

    assert result == (
        2,
        "",
        f"combupy: error: there is no migration {target} in migrations: give a migration's"
        " revision, the start of it, or zero\n",
    )
