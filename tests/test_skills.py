"""combupy's agent skills, and `combupy skills install`, which copies them into a project."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

import combupy.skills
from combupy.cli import main
from tests.support import Project

SKILLS = ["combupy-data", "combupy-modeling"]


def skills_in(folder: Path) -> list[str]:
    """The skills installed in `folder`: its subfolders with a SKILL.md."""
    return sorted(path.parent.name for path in folder.glob("*/SKILL.md"))


def test_skills_install_puts_the_skills_in_the_project(
    project: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["skills", "install"])

    assert exit_code == 0
    assert skills_in(project.root / ".claude" / "skills") == SKILLS
    assert capsys.readouterr().out == (
        "Installed the combupy-data skill in .claude/skills/combupy-data.\n"
        "Installed the combupy-modeling skill in .claude/skills/combupy-modeling.\n"
    )


def test_skills_install_puts_the_skills_in_the_target_folder_given(project: Project) -> None:
    exit_code = main(["skills", "install", "--target", "agents/skills"])

    assert exit_code == 0
    assert skills_in(project.root / "agents" / "skills") == SKILLS
    assert not (project.root / ".claude").exists()


def test_skills_install_finds_the_project_from_a_folder_within_it(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    project.write("pyproject.toml", "[tool.combupy]\n")
    (project.root / "data").mkdir()
    monkeypatch.chdir(project.root / "data")

    exit_code = main(["skills", "install"])

    assert exit_code == 0
    assert skills_in(project.root / ".claude" / "skills") == SKILLS


def test_skills_install_leaves_a_skill_you_edited_as_it_is(
    project: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["skills", "install"]) == 0
    edited = project.write(".claude/skills/combupy-data/SKILL.md", "My own way to load data.\n")
    capsys.readouterr()

    exit_code = main(["skills", "install"])

    assert exit_code == 1
    output = capsys.readouterr()
    assert output.out == (
        "The combupy-modeling skill in .claude/skills/combupy-modeling is up to date.\n"
    )
    assert output.err == (
        "combupy: error: .claude/skills/combupy-data has been edited, so it is left as it is:"
        " pass --force to replace it\n"
    )
    assert edited.read_text() == "My own way to load data.\n"


def test_skills_install_with_force_replaces_a_skill_you_edited(
    project: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["skills", "install"]) == 0
    assert main(["skills", "install", "--target", "fresh"]) == 0
    project.write(".claude/skills/combupy-data/SKILL.md", "My own way to load data.\n")
    project.write(".claude/skills/combupy-data/notes.md", "Ask Ana first.\n")
    capsys.readouterr()

    exit_code = main(["skills", "install", "--force"])

    assert exit_code == 0
    assert capsys.readouterr().out == (
        "Replaced the combupy-data skill in .claude/skills/combupy-data.\n"
        "The combupy-modeling skill in .claude/skills/combupy-modeling is up to date.\n"
    )
    installed = project.root / ".claude" / "skills" / "combupy-data"
    fresh = project.root / "fresh" / "combupy-data"
    assert files_in(installed) == files_in(fresh)


def files_in(folder: Path) -> dict[str, str]:
    """The files in `folder`, by their paths within it, with their contents."""
    return {
        path.relative_to(folder).as_posix(): path.read_text()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def test_skills_install_updates_the_skills_an_older_combupy_installed(
    project: Project, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    older = project.root / "older"
    shutil.copytree(combupy.skills.SKILLS, older)
    (older / "combupy-data" / "SKILL.md").write_text("What an older combupy taught.\n")
    with monkeypatch.context() as older_combupy:
        older_combupy.setattr(combupy.skills, "SKILLS", older)
        assert main(["skills", "install"]) == 0
    assert main(["skills", "install", "--target", "fresh"]) == 0
    capsys.readouterr()

    exit_code = main(["skills", "install"])

    assert exit_code == 0
    assert capsys.readouterr().out == (
        "Updated the combupy-data skill in .claude/skills/combupy-data.\n"
        "The combupy-modeling skill in .claude/skills/combupy-modeling is up to date.\n"
    )
    installed = project.root / ".claude" / "skills" / "combupy-data"
    assert files_in(installed) == files_in(project.root / "fresh" / "combupy-data")


def test_startproject_installs_the_skills_in_the_new_project(project: Project) -> None:
    exit_code = main(["startproject", "demo"])

    assert exit_code == 0
    assert skills_in(project.root / "demo" / ".claude" / "skills") == SKILLS
