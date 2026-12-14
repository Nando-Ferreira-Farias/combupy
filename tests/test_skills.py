"""combupy's agent skills, and `combupy skills install`, which copies them into a project.

The skills teach coding agents combupy, so what they say is checked against combupy itself: every
command and option they name against `combupy --help`, every term they set in bold against the
glossary, and their examples against a project built from them.
"""

from __future__ import annotations

import re
import shlex
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

import combupy.skills
from combupy.cli import main
from tests.support import Project

SKILLS = ["combupy-data", "combupy-modeling", "combupy-query", "combupy-timeseries"]
GLOSSARY = Path(__file__).resolve().parents[1] / "GLOSSARY.md"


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
        "Installed the combupy-query skill in .claude/skills/combupy-query.\n"
        "Installed the combupy-timeseries skill in .claude/skills/combupy-timeseries.\n"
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
        "The combupy-query skill in .claude/skills/combupy-query is up to date.\n"
        "The combupy-timeseries skill in .claude/skills/combupy-timeseries is up to date.\n"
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
        "The combupy-query skill in .claude/skills/combupy-query is up to date.\n"
        "The combupy-timeseries skill in .claude/skills/combupy-timeseries is up to date.\n"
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
        "The combupy-query skill in .claude/skills/combupy-query is up to date.\n"
        "The combupy-timeseries skill in .claude/skills/combupy-timeseries is up to date.\n"
    )
    installed = project.root / ".claude" / "skills" / "combupy-data"
    assert files_in(installed) == files_in(project.root / "fresh" / "combupy-data")


def test_startproject_installs_the_skills_in_the_new_project(project: Project) -> None:
    exit_code = main(["startproject", "demo"])

    assert exit_code == 0
    assert skills_in(project.root / "demo" / ".claude" / "skills") == SKILLS


@pytest.fixture
def skills(project: Project) -> dict[str, str]:
    """The text of every file of the skills, as `skills install` gives them, by its path within
    the skills' folder."""
    assert main(["skills", "install", "--target", "skills"]) == 0
    folder = project.root / "skills"
    return {path.relative_to(folder).as_posix(): path.read_text() for path in folder.rglob("*.md")}


def test_each_skill_is_named_after_its_folder_and_says_first_when_to_use_it(
    skills: dict[str, str],
) -> None:
    for name in SKILLS:
        front_matter = re.match(r"---\n(.*?)\n---\n", skills[f"{name}/SKILL.md"], re.DOTALL)
        assert front_matter, name
        fields = dict(line.split(": ", 1) for line in front_matter[1].splitlines())
        assert fields["name"] == name
        assert fields["description"].startswith("Use when ")


def test_the_skills_link_only_to_their_own_files(skills: dict[str, str]) -> None:
    for path, text in skills.items():
        folder = path.rpartition("/")[0]
        for target in re.findall(r"\]\(([^)]+)\)", text):
            assert f"{folder}/{target}" in skills, f"{path} links to {target}"


def test_every_command_and_option_the_skills_name_is_in_combupys_help(
    skills: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    commands = {command: help_text(capsys, command) for command in combupy_commands(capsys)}
    commands["skills install"] = help_text(capsys, "skills", "install")
    every_option = "\n".join(commands.values())
    for path, text in skills.items():
        for command, options in invocations(text):
            assert command in commands, f"{path}: combupy has no command {command}"
            for option in options:
                assert has_option(commands[command], option), f"{path}: {command} {option}"
        for option in re.findall(r"(?<![\w-])--[a-z][a-z-]*", text):
            assert has_option(every_option, option), f"{path}: no command has {option}"


def test_every_term_the_skills_set_in_bold_is_in_the_glossary(skills: dict[str, str]) -> None:
    terms = {term.lower() for term in re.findall(r"^\*\*(.+?)\*\*:$", GLOSSARY.read_text(), re.M)}
    for path, text in skills.items():
        for bold in re.findall(r"\*\*(.+?)\*\*", text):
            word = bold.lower()
            assert {word, word.removesuffix("s"), word.removesuffix("es")} & terms, (
                f"{path}: {bold} is not a term of the glossary"
            )


def test_the_skills_examples_make_a_project_whose_data_validates(
    skills: dict[str, str],
    project: Project,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The modeling skill's examples are one models module, and the data skill's example is a
    dataset folder, with a file of every kind, for that catalog."""
    assert main(["startproject", "chile"]) == 0
    chile = Project(project.root / "chile")
    monkeypatch.chdir(chile.root)
    catalog = re.findall(r"```python\n(.*?)```", skills["combupy-modeling/catalog.md"], re.DOTALL)
    chile.write("chile/models/__init__.py", "\n\n".join(catalog))
    example = r"`(data/[^`]+\.tsv)`[^\n]*:\n\n```tsv\n(.*?)```"
    files = dict(re.findall(example, skills["combupy-data/data-contract.md"], re.DOTALL))
    for path, rows in files.items():
        chile.write(path, rows)
    capsys.readouterr()

    exit_code = main(["validate"])

    assert exit_code == 0
    assert capsys.readouterr().out == "data/cl.curated: 22 facts, 0 errors, 0 warnings\n"
    kinds = {Path(path).relative_to("data/cl.curated").parts[0] for path in files}
    assert kinds == {"_dataset.tsv", "entity", "attribute", "hierarchy", "relation", "alias"}


def combupy_commands(capsys: pytest.CaptureFixture[str]) -> list[str]:
    """The commands that `combupy --help` lists."""
    section = help_text(capsys).split("\ncommands:\n", 1)[1]
    return re.findall(r"^    (\S+)", section, flags=re.MULTILINE)


def help_text(capsys: pytest.CaptureFixture[str], *command: str) -> str:
    capsys.readouterr()
    assert main([*command, "--help"]) == 0
    return capsys.readouterr().out


def has_option(help_text: str, option: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(option)}(?![\w-])", help_text) is not None


def invocations(text: str) -> Iterator[tuple[str, list[str]]]:
    """Each `combupy` command line in the code of `text` (its code spans and the lines of its code
    blocks), as the command and the options it gives."""
    blocks = re.findall(r"^```[^\n]*\n(.*?)^```", text, re.DOTALL | re.MULTILINE)
    code = re.findall(r"`([^`\n]+)`", text) + [line for b in blocks for line in b.splitlines()]
    for line in code:
        found = re.match(r"(?:uv run )?combupy (.+)", line.strip())
        if not found:
            continue
        words = shlex.split(found[1])
        if words[0].startswith("<"):
            continue
        command = " ".join(words[:2]) if words[0] == "skills" else words[0]
        yield command, [word.split("=")[0] for word in words if word.startswith("-")]
