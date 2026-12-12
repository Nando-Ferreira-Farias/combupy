"""Migrating a database: combupy's core migrations, then the project's."""

from __future__ import annotations

import pytest

from combupy.cli import main
from tests.support import Project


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
    assert first_output == "Applied combupy_0001: the registry's core tables\n"
    assert second_output == "No migrations to apply.\n"
