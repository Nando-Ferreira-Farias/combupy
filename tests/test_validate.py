"""`combupy validate [FOLDER...]`: checking dataset folders offline, without a database.

The fixture folders re-tell the Biobío/Ñuble 2018 split (see `tests/test_data_contract.py`).
cl.curated states everything it references. test.sample references Chile (`cl`), which
cl.curated claims, and test.other references the province of Diguillín, which test.sample claims.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from combupy.cli import main
from combupy.data_contract import dataset_folders
from tests.support import Project
from tests.test_data_contract import Folder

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


@pytest.mark.usefixtures("demo")
def test_a_broken_folder_fails_with_every_problem_listed(
    capsys: pytest.CaptureFixture[str],
) -> None:
    broken = Folder(Path("test.broken"))
    broken.write(
        "_dataset.tsv",
        "field|value",
        "key|test.broken",
        "kind|curated",
        "timezone|America/Santiago",
    )
    broken.write("entity/country.tsv", "key|name|exists_from|exists_to", "cl|Chile||")
    broken.write(
        "entity/commune.tsv", "key|name|exists_from|exists_to", "cl.commune.chillan|Chillán||"
    )
    broken.write(
        "entity/site.tsv", "key|name|exists_from|exists_to", "cl.site.s|Site S|2015-03-01|"
    )
    broken.write(
        "entity/machine.tsv", "key|name|exists_from|exists_to", "cl.machine.m1|M1|2015-03-01|"
    )
    broken.write(
        "attribute/site.tsv",
        "key|valid_from|valid_to|capacity_mw|status",
        "cl.site.s|2015-03-01|2020-07-01|100|operating",
        "cl.site.s|2019-01-01||130|operating",
        "cl.site.s|2020-07-01||lots|operating",
    )
    broken.write(
        "attribute/machine.tsv",
        "key|valid_from|valid_to|status|technology",
        "cl.machine.m1|2015-03-01||operating|nuclear",
    )
    broken.write(
        "hierarchy/geo_admin.tsv",
        "child|parent|valid_from|valid_to",
        "cl|||",
        "cl.commune.chillan|cl||",
        "cl.site.s|cl.commune.chillan|2014-06-01|",
    )
    broken.write(
        "hierarchy/site_composition.tsv",
        "child|parent|valid_from|valid_to",
        "cl.machine.m1|cl.site.t|2018-01-01|",
    )

    exit_code, out, err = run(["validate", "test.broken"], capsys)

    assert (exit_code, err) == (1, "")
    assert out.splitlines() == [
        "test.broken/attribute/machine.tsv:2: technology: the code table technology has no code"
        " nuclear",
        "test.broken/attribute/site.tsv:4: capacity_mw: 'lots' is not a number",
        "test.broken: cl.site.s: its edge in geo_admin in [2014-06-01T04:00:00+00:00, ∞) lies"
        " outside its lifetime [2015-03-01T03:00:00+00:00, ∞)",
        "test.broken: cl.commune.chillan: geo_admin does not allow a commune under a country (cl)",
        "test.broken: cl.site.s: its site versions in"
        " [2015-03-01T03:00:00+00:00, 2020-07-01T04:00:00+00:00) and"
        " [2019-01-01T03:00:00+00:00, ∞) overlap",
        "test.broken: warning: cl.site.t: test.broken references it but doesn't claim it, so"
        " another dataset must claim it",
        "test.broken: 10 facts, 5 errors, 1 warning",
    ]


def test_with_no_folder_validate_checks_every_dataset_folder_in_the_data_folder(
    demo: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    shutil.copytree(DATA, demo.root / "data", dirs_exist_ok=True)

    exit_code, out, err = run(["validate"], capsys)

    assert (exit_code, err) == (0, "")
    assert out.splitlines() == [
        "data/cl.curated: 5 facts, 0 errors, 0 warnings",
        "data/test.other: warning: cl.province.diguillin: test.other references it but doesn't"
        " claim it, so another dataset must claim it",
        "data/test.other: 5 facts, 0 errors, 1 warning",
        "data/test.sample: warning: cl: test.sample references it but doesn't claim it, so"
        " another dataset must claim it",
        "data/test.sample: 35 facts, 0 errors, 1 warning",
    ]


def test_dataset_folders_are_the_folders_holding_a_dataset_file_at_any_depth(
    tmp_path: Path,
) -> None:
    for folder in ("b.second", "a.first", "chile/c.third", ".hidden/d.fourth"):
        Folder(tmp_path / folder).write("_dataset.tsv", "field|value")
    (tmp_path / "no.dataset" / "entity").mkdir(parents=True)

    assert dataset_folders(tmp_path) == [
        tmp_path / "a.first",
        tmp_path / "b.second",
        tmp_path / "chile" / "c.third",
    ]
    assert dataset_folders(tmp_path / "a.first") == [tmp_path / "a.first"]
    assert dataset_folders(tmp_path / "missing") == []


@pytest.mark.usefixtures("demo")
def test_with_no_folder_and_no_dataset_folder_in_the_data_folder_validate_is_a_usage_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code, out, err = run(["validate"], capsys)

    assert (exit_code, out) == (2, "")
    assert err == (
        "combupy: error: there is no dataset folder (a folder with a _dataset.tsv) in data:"
        " give the folders to validate, or set DATA_DIR\n"
    )


@pytest.mark.usefixtures("demo")
def test_validate_fails_when_any_folder_it_checks_has_a_problem(
    capsys: pytest.CaptureFixture[str],
) -> None:
    clean = DATA / "cl.curated"

    exit_code, out, err = run(["validate", str(clean), "cl.typo"], capsys)

    assert (exit_code, err) == (1, "")
    assert out.splitlines() == [
        f"{clean}: 5 facts, 0 errors, 0 warnings",
        "cl.typo: there is no such folder",
        "cl.typo: 0 facts, 1 error, 0 warnings",
    ]


@pytest.mark.usefixtures("demo")
def test_every_kind_of_fact_may_reference_keys_the_folder_does_not_claim(
    capsys: pytest.CaptureFixture[str],
) -> None:
    folder = Folder(Path("test.refs"))
    folder.write("_dataset.tsv", "field|value", "key|test.refs", "kind|source")
    folder.write("entity/machine.tsv", "key|name|exists_from|exists_to", "cl.machine.m1|M1||")
    folder.write(
        "attribute/machine.tsv",
        "key|valid_from|valid_to|status|backs_up",
        "cl.machine.m1|||operating|cl.site.backup",
    )
    folder.write(
        "attribute/site.tsv", "key|valid_from|valid_to|capacity_mw|status", "cl.site.a|||9|planned"
    )
    folder.write(
        "relation/supply.tsv",
        "machine|site|valid_from|valid_to|share",
        "cl.machine.m1|cl.site.b|||1",
    )
    folder.write("alias/cl.cen.tsv", "key|code|valid_from|valid_to", "cl.site.c|C1||")
    folder.write(
        "hierarchy/site_composition.tsv",
        "child|parent|valid_from|valid_to",
        "cl.machine.m1|cl.site.d||",
        "cl.site.e|||",
    )

    exit_code, out, err = run(["validate", "test.refs"], capsys)

    assert (exit_code, err) == (0, "")
    assert out.splitlines() == [
        *(
            f"test.refs: warning: cl.site.{site}: test.refs references it but doesn't claim it,"
            " so another dataset must claim it"
            for site in ("a", "b", "backup", "c", "d", "e")
        ),
        "test.refs: 7 facts, 0 errors, 6 warnings",
    ]
