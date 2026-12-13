"""`combupy apply [FOLDER...]`: the plan that brings the registry in line with dataset folders,
carried out with `--execute`.

The project's data folder holds the test project's three dataset folders (Biobío and Ñuble around
the 2018 split): cl.curated claims Chile, test.sample the regions, provinces and communes under
it, and test.other places Pinto under test.sample's province Diguillín.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from combupy.cli import main
from tests.support import Project

TEST_DATA = Path(__file__).parent / "testproject" / "data"


@pytest.fixture
def data(demo: Project) -> Path:
    """The demo project's data folder, holding a copy of the test project's dataset folders."""
    folder = demo.root / "data"
    shutil.copytree(TEST_DATA, folder, dirs_exist_ok=True)
    return folder


def run(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    capsys.readouterr()
    exit_code = main(argv)
    captured = capsys.readouterr()
    return exit_code, captured.out, captured.err


def apply_json(argv: list[str], capsys: pytest.CaptureFixture[str]) -> Any:
    exit_code, out, err = run(["apply", *argv, "--json"], capsys)
    assert (exit_code, err) == (0, "")
    return json.loads(out)


def inserted(plan: Any, kind: str) -> list[str]:
    """The subjects of a plan's inserts of a kind of fact: keys, or an edge's child."""
    return [fact.get("key", fact.get("child")) for fact in plan["inserts"][kind]]


def entity_exists(key: str, capsys: pytest.CaptureFixture[str]) -> bool:
    exit_code, _, _ = run(["show", key], capsys)
    return exit_code == 0


@pytest.mark.usefixtures("data")
def test_apply_shows_the_plan_execute_carries_it_out_and_then_the_plan_is_empty(
    capsys: pytest.CaptureFixture[str],
) -> None:
    shown = apply_json([], capsys)

    assert shown["executed"] is False
    assert [plan["dataset"] for plan in shown["plans"]] == [
        "cl.curated",
        "test.other",
        "test.sample",
    ]
    curated, other, sample = shown["plans"]
    assert inserted(curated, "claims") == ["cl"]
    assert inserted(other, "edges") == ["cl.commune.pinto", "cl.site.s"]
    assert "cl.province.diguillin" in sample["created"]
    assert shown["violations"] == []
    assert not entity_exists("cl.province.diguillin", capsys)

    executed = apply_json(["--execute"], capsys)

    assert executed["executed"] is True
    assert executed["plans"] == shown["plans"]
    assert entity_exists("cl.province.diguillin", capsys)

    again = apply_json([], capsys)

    kinds = ("claims", "attributes", "edges", "aliases", "relations")
    nothing: dict[str, list[Any]] = {kind: [] for kind in kinds}
    assert again["plans"] == [
        {
            "dataset": dataset,
            "inserts": nothing,
            "closes": nothing,
            "deletes": nothing,
            "created": [],
            "removed": [],
            "priority_change": None,
        }
        for dataset in ("cl.curated", "test.other", "test.sample")
    ]


def test_a_row_removed_from_a_file_stays_with_no_delete_and_goes_without_it(
    data: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    apply_json(["--execute"], capsys)
    sites = data / "test.sample" / "attribute" / "site.tsv"
    lines = sites.read_text().splitlines(keepends=True)
    sites.write_text("".join(line for line in lines if not line.startswith("cl.site.t\t")))

    kept = apply_json(["--execute", "--no-delete"], capsys)

    assert all(not facts for plan in kept["plans"] for facts in plan["deletes"].values())
    assert site_t_capacity(capsys) == "20"

    deleted = apply_json(["--execute"], capsys)

    sample = deleted["plans"][2]
    assert [version["key"] for version in sample["deletes"]["attributes"]] == ["cl.site.t"]
    assert site_t_capacity(capsys) is None


def site_t_capacity(capsys: pytest.CaptureFixture[str]) -> str | None:
    """Site T's capacity as `show` gives it, None if no dataset gives it one."""
    exit_code, out, _ = run(["show", "cl.site.t", "--json"], capsys)
    assert exit_code == 0
    versions = json.loads(out)["attributes"]
    return next((v["attributes"]["capacity_mw"] for v in versions if v["type"] == "site"), None)


def drop_row(file: Path, key: str) -> None:
    """Remove the rows of `file` whose first cell is `key`."""
    lines = file.read_text().splitlines(keepends=True)
    file.write_text("".join(line for line in lines if line.split("\t")[0] != key))


def test_folders_that_break_rules_exit_1_with_every_violation_and_change_nothing(
    data: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    apply_json(["--execute"], capsys)
    drop_row(data / "test.sample" / "entity" / "province.tsv", "cl.province.diguillin")

    exit_code, out, err = run(["apply", "--execute", "--json"], capsys)

    assert (exit_code, err) == (1, "")
    shown = json.loads(out)
    assert shown["executed"] is False
    violations = sorted((v["dataset"], v["message"]) for v in shown["violations"])
    assert [dataset for dataset, _ in violations] == [
        "test.other",
        "test.sample",
        "test.sample",
        "test.sample",
    ]
    assert all("cl.province.diguillin" in message for _, message in violations)
    assert violations[0][1].startswith("cl.commune.pinto: ")
    assert violations[0][1].endswith(
        ", now that test.sample no longer claims cl.province.diguillin"
    )
    assert [plan["removed"] for plan in shown["plans"]] == [[], [], ["cl.province.diguillin"]]
    assert entity_exists("cl.province.diguillin", capsys)


@pytest.fixture
def other_changed(data: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Every folder applied, then test.other's folder changed: its priority goes from 100 to 50,
    its version of site S's attributes ends on 2020-01-01, and it no longer places site S under
    Pinto."""
    apply_json(["--execute"], capsys)
    other = data / "test.other"
    dataset = other / "_dataset.tsv"
    dataset.write_text(dataset.read_text().replace("priority\t100", "priority\t50"))
    sites = other / "attribute" / "site.tsv"
    sites.write_text(sites.read_text().replace("2014-06-01\t\t95", "2014-06-01\t2020-01-01\t95"))
    drop_row(other / "hierarchy" / "geo_admin.tsv", "cl.site.s")


@pytest.mark.usefixtures("other_changed")
def test_apply_json_gives_each_plans_inserts_closes_deletes_and_priority_change(
    capsys: pytest.CaptureFixture[str],
) -> None:
    shown = apply_json([], capsys)

    curated, other, sample = shown["plans"]
    assert other["priority_change"] == {"old": 100, "new": 50}
    assert other["closes"]["attributes"] == [
        {
            "key": "cl.site.s",
            "type": "site",
            "attributes": {"capacity_mw": "95", "status": "operating"},
            "valid": {"from": "2014-06-01T00:00:00-04:00", "to": None},
            "end": "2020-01-01T00:00:00-03:00",
        }
    ]
    assert other["deletes"]["edges"] == [
        {
            "hierarchy": "geo_admin",
            "child": "cl.site.s",
            "parent": "cl.commune.pinto",
            "valid": {"from": "2018-09-06T00:00:00-03:00", "to": None},
        }
    ]
    assert [facts for facts in other["inserts"].values() if facts] == []
    assert curated["priority_change"] is None
    assert sample["priority_change"] is None


CURATED_PLAN = """\
cl.curated: 5 inserts
  claims:
    + cl  Chile (country)  [-∞, ∞)
  attributes:
    + cl  country: currency=CLP timezone=America/Santiago  [-∞, ∞)
  edges:
    + cl  geo_admin: a root  [-∞, ∞)
  aliases:
    + cl  iso3166.alpha2 CL  [-∞, ∞)
    + cl  iso3166.alpha3 CHL  [-∞, ∞)
  creates cl
"""


@pytest.mark.usefixtures("data")
def test_apply_prints_the_plan_of_the_folders_it_names_and_whether_it_was_carried_out(
    capsys: pytest.CaptureFixture[str],
) -> None:
    planned = run(["apply", "data/cl.curated"], capsys)
    executed = run(["apply", "data/cl.curated", "--execute"], capsys)

    assert planned == (
        0,
        CURATED_PLAN + "\nNothing has changed: run apply with --execute to carry out the plan.\n",
        "",
    )
    assert executed == (0, CURATED_PLAN + "\nThe plan is carried out.\n", "")


@pytest.mark.usefixtures("other_changed")
def test_apply_prints_closes_deletes_and_a_priority_change(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code, out, err = run(["apply"], capsys)

    assert (exit_code, err) == (0, "")
    assert out.splitlines()[:6] == [
        "cl.curated: nothing to change",
        "test.other: 1 close, 1 delete, priority 100 → 50",
        "  attributes:",
        "    ~ cl.site.s  site: capacity_mw=95 status=operating"
        "  [2014-06-01, ∞) → [2014-06-01, 2020-01-01)",
        "  edges:",
        "    - cl.site.s  geo_admin: under cl.commune.pinto  [2018-09-06, ∞)",
    ]
    assert out.splitlines()[6] == "test.sample: nothing to change"


@pytest.mark.usefixtures("demo")
def test_apply_with_no_dataset_folder_in_the_data_folder_is_a_usage_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code, out, err = run(["apply"], capsys)

    assert (exit_code, out) == (2, "")
    assert err == (
        "combupy: error: there is no dataset folder (a folder with a _dataset.tsv) in data:"
        " give the folders to apply, or set DATA_DIR\n"
    )


def test_folders_with_problems_exit_1_with_every_problem_and_change_nothing(
    data: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sites = data / "test.sample" / "attribute" / "site.tsv"
    sites.write_text(sites.read_text().replace("\t20\t", "\ttwenty\t"))

    exit_code, out, err = run(["apply", "data/test.sample", "data/nowhere", "--execute"], capsys)

    assert (exit_code, out) == (1, "")
    first, *problems = err.splitlines()
    assert first == "combupy: error: the folders have 2 problems, so nothing has changed:"
    assert [problem.split(": ")[0] for problem in problems] == [
        "  data/test.sample/attribute/site.tsv:4",
        "  data/nowhere",
    ]
    assert problems[1] == "  data/nowhere: there is no such folder"
    assert not entity_exists("cl.site.s", capsys)


def test_two_folders_of_one_dataset_exit_1(data: Path, capsys: pytest.CaptureFixture[str]) -> None:
    shutil.copytree(data / "test.sample", data / "copy")

    exit_code, out, err = run(["apply"], capsys)

    assert (exit_code, out) == (1, "")
    assert err == (
        "combupy: error: data/copy and data/test.sample are both the dataset test.sample, so"
        " nothing has changed\n"
    )


def test_apply_prints_the_refused_plan_and_every_violation_as_an_error(
    data: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    apply_json(["--execute"], capsys)
    drop_row(data / "test.sample" / "entity" / "province.tsv", "cl.province.diguillin")

    exit_code, out, err = run(["apply"], capsys)

    assert exit_code == 1
    assert "  removes cl.province.diguillin\n" in out
    assert "--execute" not in out
    first, *violations = err.splitlines()
    assert first == "combupy: error: the plan breaks 4 rules, so nothing has changed:"
    assert len(violations) == 4
    assert (
        "  test.other: cl.commune.pinto: no dataset claims cl.province.diguillin, so it can't be"
        " its parent in geo_admin, now that test.sample no longer claims cl.province.diguillin"
    ) in violations
