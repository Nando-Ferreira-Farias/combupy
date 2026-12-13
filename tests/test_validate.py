"""`combupy validate [FOLDER...]`: checking dataset folders offline, without a database.

The fixture folders re-tell the Biobío/Ñuble 2018 split (see `tests/test_data_contract.py`).
cl.curated states everything it references. test.sample references Chile (`cl`), which
cl.curated claims, and test.other references the province of Diguillín, which test.sample claims.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from combupy.cli import main
from tests.support import Project

DATA = Path(__file__).parent / "testproject" / "data"
"""The test project's dataset folders: cl.curated, test.sample and test.other."""


@pytest.fixture
def demo(project: Project, monkeypatch: pytest.MonkeyPatch) -> Project:
    """A project made by `startproject demo`, run from its directory, with the test project's
    catalog and no database configured."""
    assert main(["startproject", "demo"]) == 0
    monkeypatch.chdir(project.root / "demo")
    monkeypatch.setenv("COMBUPY_MODELS", "tests.testproject.models")
    return Project(project.root / "demo")


def run(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    capsys.readouterr()
    exit_code = main(argv)
    captured = capsys.readouterr()
    return exit_code, captured.out, captured.err


@pytest.mark.usefixtures("demo")
def test_a_folder_that_states_everything_it_references_is_valid_without_a_database(
    capsys: pytest.CaptureFixture[str],
) -> None:
    folder = DATA / "cl.curated"

    exit_code, out, err = run(["validate", str(folder)], capsys)

    assert (exit_code, err) == (0, "")
    assert out == f"{folder}: 5 facts, 0 errors, 0 warnings\n"


@pytest.mark.usefixtures("demo")
def test_a_key_that_a_folder_references_without_claiming_it_is_a_warning(
    capsys: pytest.CaptureFixture[str],
) -> None:
    folder = DATA / "test.other"

    exit_code, out, err = run(["validate", str(folder)], capsys)

    assert (exit_code, err) == (0, "")
    assert out.splitlines() == [
        f"{folder}: warning: cl.province.diguillin: test.other references it but doesn't claim"
        " it, so another dataset must claim it",
        f"{folder}: 5 facts, 0 errors, 1 warning",
    ]
