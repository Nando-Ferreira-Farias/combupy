"""combupy's agent skills, and `combupy skills install`, which copies them into a project.

The skills teach coding agents combupy, so what they say is checked against combupy itself: every
command and option they name against `combupy --help`, every term they set in bold against the
glossary, every setting against the settings, their JSON against the query model, the Python the
time-series skills call against `combupy.timeseries`, and their examples against a project built
from them.
"""

from __future__ import annotations

import ast
import dataclasses
import importlib
import inspect
import json
import re
import shlex
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from pydantic import ValidationError

import combupy.registry
import combupy.skills
import combupy.timeseries
from combupy.cli import main
from combupy.conf import ENV_PREFIX, KNOWN
from combupy.timeseries import (
    VALUE_TYPES,
    Query,
    QueryBuilder,
    QueryError,
    QueryResult,
    read_points,
)
from combupy.timeseries.definitions import POINT_COLUMNS
from combupy.timeseries.ticker_files import read_ticker_files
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


ACRONYMS = {"DST", "IANA", "ISO", "JSON", "NULL", "SQL", "TSV", "UTC", "UTF"}
"""The upper-case words the skills use that name neither a setting nor a ticker."""


def test_every_setting_the_skills_name_is_one_of_combupys_settings(skills: dict[str, str]) -> None:
    """A word in capitals is a setting, the environment variable that overrides one, the code of
    a ticker of the examples, or one of a few acronyms."""
    settings = set(KNOWN) | {f"{ENV_PREFIX}{name}" for name in KNOWN}
    tickers = {row[0] for row in example_tickers(skills)}
    for path, text in skills.items():
        for word in re.findall(r"\b[A-Z][A-Z0-9_]{2,}\b", text):
            assert word in settings | tickers | ACRONYMS, f"{path}: {word} is no setting"


@pytest.fixture
def chile(
    skills: dict[str, str], project: Project, monkeypatch: pytest.MonkeyPatch
) -> dict[str, str]:
    """The skills' examples as one project, `chile`, with time series on and no database, run
    from its folder: the modeling skill's examples are its models module, the data skill's
    example a dataset folder, and the timeseries skill's examples its ticker files. Returns the
    examples' data files, by their paths in the project."""
    assert main(["startproject", "chile"]) == 0
    chile = Project(project.root / "chile")
    monkeypatch.chdir(chile.root)
    monkeypatch.setenv("COMBUPY_TIMESERIES", "true")
    catalog = re.findall(r"```python\n(.*?)```", skills["combupy-modeling/catalog.md"], re.DOTALL)
    chile.write("chile/models/__init__.py", "\n\n".join(catalog))
    files = example_files(skills)
    for path, rows in files.items():
        chile.write(path, rows)
    return files


def test_the_skills_examples_make_a_project_whose_data_and_tickers_validate(
    chile: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    """The data skill's example is a dataset folder with a file of every kind, and the timeseries
    skill's examples are both ticker files, for the modeling skill's catalog."""
    capsys.readouterr()

    exit_code = main(["validate"])

    assert exit_code == 0
    assert capsys.readouterr().out == (
        "data/cl.curated: 22 facts, 0 errors, 0 warnings\ndata: 2 tickers, 0 errors, 0 warnings\n"
    )
    dataset = [Path(path).relative_to("data") for path in chile if path.count("/") > 1]
    kinds = {path.parts[1] for path in dataset}
    assert kinds == {"_dataset.tsv", "entity", "attribute", "hierarchy", "relation", "alias"}
    assert set(chile) - {f"data/{path}" for path in dataset} == {
        "data/tickers.tsv",
        "data/ticker_dimensions.tsv",
    }


@pytest.mark.usefixtures("timeseries")
def test_the_time_series_skills_examples_run_in_a_project_built_from_the_skills(
    skills: dict[str, str], chile: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    """On a database, the project of the skills' examples migrates and applies as the timeseries
    skill's steps say, its points examples write, and each of the query skill's queries reads,
    the Python one reading what its JSON form reads."""
    steps = skills["combupy-timeseries/SKILL.md"]
    assert main(["makemigrations", "-m", "Chile"]) == 0
    capsys.readouterr()

    assert main(["migrate"]) == 0
    assert "Applied timeseries_0001: the ticker and series tables\n" in capsys.readouterr().out
    assert main(["apply", "--execute"]) == 0
    applied = capsys.readouterr().out
    for shown in ("tickers: 2 creates\n", "The plan is carried out.\n"):
        assert shown in applied
    for quoted in (
        "Applied timeseries_0001: the ticker and series tables",
        "The plan is carried out.",
    ):
        assert f"`{quoted}`" in steps
    loader: dict[str, object] = {}
    for block in python_blocks(skills["combupy-timeseries/points.md"]):
        exec(block, loader)
    reader: dict[str, object] = {}
    for block in python_blocks(skills["combupy-query/SKILL.md"]):
        exec(block, reader)
    query, *other_queries = json_blocks(skills["combupy-query/SKILL.md"])
    assert other_queries == []
    assert reader["result"] == read_points(Query.model_validate_json(query))
    for block in json_blocks(skills["combupy-query/query-model.md"]):
        assert read_points(Query.model_validate_json(block)).records, block


def python_blocks(text: str) -> list[str]:
    """The Python code blocks of `text`."""
    return re.findall(r"^```python\n(.*?)^```", text, re.DOTALL | re.MULTILINE)


def test_every_json_query_the_skills_show_is_one_the_query_model_reads_for_its_ticker(
    skills: dict[str, str], chile: dict[str, str]
) -> None:
    """Each JSON code block is a query of a ticker of the timeseries skill's examples, which the
    query model reads, and which states one fit operation for each of the ticker's dimensions."""
    tickers = {
        ticker.code: ticker for ticker in read_ticker_files("data").desired_tickers().tickers
    }
    blocks = [(path, block) for path, text in skills.items() for block in json_blocks(text)]
    assert {path for path, _ in blocks} == {
        "combupy-query/SKILL.md",
        "combupy-query/query-model.md",
    }
    catalog = combupy.registry.current().catalog
    for path, block in blocks:
        query = Query.model_validate_json(block)
        assert query.problems(tickers[query.ticker], catalog) == [], f"{path}: {block}"


def test_every_json_object_the_skills_show_is_a_part_of_a_query(skills: dict[str, str]) -> None:
    """Each code span that holds a JSON object is a part of a query that the query model reads:
    a dimension's operation, an under selector, an issue mode or a resampling."""
    for path, text in skills.items():
        for span in json_spans(text):
            assert is_query_part(json.loads(span)), f"{path}: {span} is no part of a query"


def is_query_part(part: object) -> bool:
    """Whether the query model reads `part` in one of the places of a query that take an object."""
    for place in (
        {"dimensions": {"power_plant": part}},
        {"dimensions": {"power_plant": {"keep": {}, "under": part}}},
        {"issue": part},
        {"resample": part},
    ):
        try:
            Query.model_validate({"ticker": "FPOWERGEN", **place})
        except ValidationError:
            continue
        return True
    return False


def test_every_word_the_query_skill_sets_in_code_is_the_query_models_or_its_examples(
    skills: dict[str, str],
) -> None:
    """Each lower-case word that the query skill sets as code is a key or a value of the query
    model's JSON form (`true` and `false` too), a length of time it resamples by, a field or a
    column of a query's result or of its error, a value type, or a dimension or a value of the
    examples."""
    schema = Query.model_json_schema(by_alias=True)
    model = {*properties_in(schema), *allowed_in(schema), "true", "false", *VALUE_TYPES}
    every = schema["$defs"]["Resample"]["properties"]["every"]["pattern"]
    result = {field.name for field in dataclasses.fields(QueryResult)} | set(POINT_COLUMNS)
    result |= set(vars(QueryError("FPOWERGEN", [])))
    dimensions = example_files(skills)["data/ticker_dimensions.tsv"].splitlines()[1:]
    examples = {row.split("\t")[1] for row in dimensions}
    texts = {path: text for path, text in skills.items() if path.startswith("combupy-query/")}
    for text in texts.values():
        for document in [*json_blocks(text), *json_spans(text)]:
            examples |= set(strings_in(json.loads(document)))
    for path, text in texts.items():
        for word in re.findall(r"`([a-z][a-z0-9_]*)`", text):
            assert word in model | result | examples or re.fullmatch(every, f"1 {word}"), (
                f"{path}: {word} is neither the query model's nor its examples'"
            )


def json_blocks(text: str) -> list[str]:
    """The JSON code blocks of `text`."""
    return re.findall(r"^```json\n(.*?)^```", text, re.DOTALL | re.MULTILINE)


def json_spans(text: str) -> list[str]:
    """The code spans of `text` that hold a JSON object."""
    return re.findall(r"`(\{[^`\n]*)`", text)


def strings_in(document: object) -> Iterator[str]:
    """The strings of the JSON `document` that are values, not keys."""
    if isinstance(document, str):
        yield document
    elif isinstance(document, dict):
        for value in document.values():
            yield from strings_in(value)
    elif isinstance(document, list):
        for item in document:
            yield from strings_in(item)


def properties_in(schema: object) -> Iterator[str]:
    """The names of the properties that the JSON Schema `schema` and its definitions describe."""
    if isinstance(schema, dict):
        yield from schema.get("properties", {})
        for value in schema.values():
            yield from properties_in(value)


def allowed_in(schema: object) -> Iterator[object]:
    """The values that the JSON Schema `schema` lists (`enum`) or fixes (`const`) anywhere."""
    if isinstance(schema, dict):
        yield from schema.get("enum", [])
        if "const" in schema:
            yield schema["const"]
        for value in schema.values():
            yield from allowed_in(value)
    elif isinstance(schema, list):
        for item in schema:
            yield from allowed_in(item)


def test_every_function_and_method_the_time_series_skills_call_is_combupys_with_its_keywords(
    skills: dict[str, str],
) -> None:
    """In the code of the timeseries and query skills, each function called is one of
    `combupy.timeseries`, each method one of a query builder, a query or a query's result, and
    each keyword argument one that the function or a method of that name takes."""
    functions = {name: [getattr(combupy.timeseries, name)] for name in combupy.timeseries.__all__}
    methods: dict[str, list[Callable[..., object]]] = {}
    for kind in (QueryBuilder, Query, QueryResult):
        for name in dir(kind):
            if not name.startswith("_") and callable(getattr(kind, name)):
                methods.setdefault(name, []).append(getattr(kind, name))
    calls = 0
    for path, text in skills.items():
        if not path.startswith(("combupy-timeseries/", "combupy-query/")):
            continue
        for code in python_code(text):
            for node in ast.walk(code):
                if isinstance(node, ast.ImportFrom):
                    module = importlib.import_module(str(node.module))
                    for alias in node.names:
                        assert hasattr(module, alias.name), f"{path}: {node.module}.{alias.name}"
                if not isinstance(node, ast.Call):
                    continue
                calls += 1
                if isinstance(node.func, ast.Name):
                    called = functions.get(node.func.id, [])
                    assert called, f"{path}: combupy.timeseries has no {node.func.id}"
                else:
                    assert isinstance(node.func, ast.Attribute), f"{path}: {ast.unparse(node)}"
                    called = methods.get(node.func.attr, [])
                    assert called, f"{path}: no query builder, query or result has {node.func.attr}"
                for keyword in node.keywords:
                    assert any(takes(each, keyword.arg) for each in called), (
                        f"{path}: {ast.unparse(node.func)} takes no keyword {keyword.arg}"
                    )
    assert calls > 0


def python_code(text: str) -> Iterator[ast.Module]:
    """The Python code of `text`: each of its Python code blocks, and each of its code spans that
    is Python, such as `get_ticker("FPOWERGEN")` or a builder method's call, `.pivot("fuel")`."""
    for block in python_blocks(text):
        yield ast.parse(block)
    for span in re.findall(r"`([^`\n]+)`", text):
        try:
            yield ast.parse(f"builder{span}" if span.startswith(".") else span)
        except SyntaxError:
            continue


def takes(function: Callable[..., object], keyword: str | None) -> bool:
    """Whether `function` takes the keyword argument `keyword` (None: `**` arguments)."""
    parameters = inspect.signature(function).parameters.values()
    return keyword in {parameter.name for parameter in parameters} or any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD for parameter in parameters
    )


EXAMPLE_FILE = r"`(data/[^`]+\.tsv)`[^\n]*:\n\n```tsv\n(.*?)```"
"""A file of the skills' examples: its path in the project, then its rows in a TSV code block."""


def example_files(skills: dict[str, str]) -> dict[str, str]:
    """The files of the skills' examples, by their paths in the project: the data skill's dataset
    folder and the timeseries skill's ticker files."""
    return {
        path: rows
        for text in skills.values()
        for path, rows in re.findall(EXAMPLE_FILE, text, re.S)
    }


def example_tickers(skills: dict[str, str]) -> list[tuple[str, ...]]:
    """The rows of the ticker file `tickers.tsv` of the skills' examples, its header left out."""
    rows = example_files(skills)["data/tickers.tsv"].splitlines()[1:]
    return [tuple(row.split("\t")) for row in rows]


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
