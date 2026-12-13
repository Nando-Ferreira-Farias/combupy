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
