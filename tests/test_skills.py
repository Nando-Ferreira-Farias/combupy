"""combupy's agent skills, and `combupy skills install`, which copies them into a project.

The skills teach coding agents combupy, so what they say is checked against combupy itself: every
command and option they name against `combupy --help`, every extra against combupy's package,
every term they set in bold against the glossary, every setting against the settings, their JSON
against the query model, the Python the time-series skills call against `combupy.timeseries`, the
routes, parameters, media types and requests they show against the OpenAPI document of a
project's application, and their examples against a project built from them, the requests'
answers against what the Python examples read.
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
from http import HTTPMethod
from importlib.metadata import metadata
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import httpx2
import pytest
from pydantic import ValidationError
from starlette.testclient import TestClient

import combupy.registry
import combupy.skills
import combupy.timeseries
from combupy.cli import main
from combupy.conf import ENV_PREFIX, KNOWN
from combupy.timeseries import (
    VALUE_TYPES,
    PointCount,
    Query,
    QueryBuilder,
    QueryError,
    QueryResult,
    read_points,
)
from combupy.timeseries.definitions import POINT_COLUMNS
from combupy.timeseries.ticker_files import read_ticker_files
from combupy.web import get_asgi_application
from combupy.web.application import OPENAPI_PATH
from tests.support import Project
from tests.test_api_formats import (
    as_arrow,
    as_csv,
    from_arrow_stream,
    from_csv,
    from_parquet,
)
from tests.test_api_values import as_json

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
    """Each combupy command a skill runs, and each option it gives, is in `combupy --help`, and so
    is any other option the skill names, but a curl command's: those are curl's, and each is one
    that the skills' requests may give (`CURL_OPTIONS`)."""
    commands = {command: help_text(capsys, command) for command in combupy_commands(capsys)}
    commands["skills install"] = help_text(capsys, "skills", "install")
    every_option = "\n".join(commands.values())
    for path, text in skills.items():
        for command, options in invocations(text):
            assert command in commands, f"{path}: combupy has no command {command}"
            for option in options:
                assert has_option(commands[command], option), f"{path}: {command} {option}"
        for option in re.findall(r"(?<![\w-])--[a-z][a-z-]*", strip_curl_commands(text)):
            assert has_option(every_option, option), f"{path}: no command has {option}"
        list(requests_in(text))  # Reading each curl command checks the options it gives.


def test_every_extra_the_skills_name_is_one_of_combupys(skills: dict[str, str]) -> None:
    """Each extra a skill names, such as `combupy[arrow]`, is one that combupy's package
    provides."""
    extras = set(metadata("combupy").get_all("Provides-Extra") or [])
    named = 0
    for path, text in skills.items():
        for extra in re.findall(r"\bcombupy\[([^\]]+)\]", text):
            named += 1
            assert extra in extras, f"{path}: combupy has no extra {extra}"
    assert named > 0


def test_every_term_the_skills_set_in_bold_is_in_the_glossary(skills: dict[str, str]) -> None:
    terms = {term.lower() for term in re.findall(r"^\*\*(.+?)\*\*:$", GLOSSARY.read_text(), re.M)}
    for path, text in skills.items():
        for bold in re.findall(r"\*\*(.+?)\*\*", text):
            word = bold.lower()
            assert {word, word.removesuffix("s"), word.removesuffix("es")} & terms, (
                f"{path}: {bold} is not a term of the glossary"
            )


ACRONYMS = {"CSV", "DST", "HTTP", "IANA", "ISO", "JSON", "NULL", "SQL", "TSV", "URL", "UTC", "UTF"}
"""The upper-case words the skills use that name neither a setting, a ticker nor an HTTP
method."""


def test_every_setting_the_skills_name_is_one_of_combupys_settings(
    skills: dict[str, str], openapi: dict[str, Any]
) -> None:
    """A word in capitals is a setting, the environment variable that overrides one, the code of
    a ticker of the examples, an HTTP method that a route of a project's application answers, the
    name of a file of the skills (`SKILL.md`), or one of a few acronyms."""
    settings = set(KNOWN) | {f"{ENV_PREFIX}{name}" for name in KNOWN}
    tickers = {row[0] for row in example_tickers(skills)}
    methods = {method.upper() for item in openapi["paths"].values() for method in item}
    files = {Path(path).name for path in skills}
    for path, text in skills.items():
        for word, extension in re.findall(r"\b([A-Z][A-Z0-9_]{2,})\b(\.md)?", text):
            if extension:
                assert f"{word}.md" in files, f"{path}: the skills have no file {word}.md"
            elif word in HTTPMethod.__members__:
                assert word in methods, f"{path}: no route answers {word}"
            else:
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
    skills: dict[str, str], openapi: dict[str, Any]
) -> None:
    """Each lower-case word that the query skill sets as code is a key or a value of the query
    model's JSON form (`true` and `false` too), a length of time it resamples by, a field or a
    column of a query's result, of its count or of its error, a value type, a dimension, its
    entity type or a value of the examples, or a parameter, a field or a value of the OpenAPI
    document of a project's application."""
    schema = Query.model_json_schema(by_alias=True)
    model = {*properties_in(schema), *allowed_in(schema), "true", "false", *VALUE_TYPES}
    every = schema["$defs"]["Resample"]["properties"]["every"]["pattern"]
    result = {field.name for field in dataclasses.fields(QueryResult)} | set(POINT_COLUMNS)
    result |= {field.name for field in dataclasses.fields(PointCount)}
    result |= set(vars(QueryError("FPOWERGEN", [])))
    http = {*parameters_in(openapi), *properties_in(openapi), *allowed_in(openapi)}
    dimensions = example_files(skills)["data/ticker_dimensions.tsv"].splitlines()[1:]
    examples = {row.split("\t")[1] for row in dimensions}
    examples |= {row.split("\t")[3] for row in dimensions} - {""}
    texts = {path: text for path, text in skills.items() if path.startswith("combupy-query/")}
    for text in texts.values():
        for document in [*json_blocks(text), *json_spans(text)]:
            examples |= set(strings_in(json.loads(document)))
    for path, text in texts.items():
        for word in re.findall(r"`([a-z][a-z0-9_]*)`", text):
            known = model | result | examples | http
            assert word in known or re.fullmatch(every, f"1 {word}"), (
                f"{path}: {word} is neither the query model's, the API's nor its examples'"
            )


def parameters_in(openapi: dict[str, Any]) -> Iterator[str]:
    """The names of the parameters of the operations of the OpenAPI document `openapi`."""
    for item in openapi["paths"].values():
        for operation in item.values():
            for parameter in operation.get("parameters", []):
                yield parameter["name"]


def json_blocks(text: str) -> list[str]:
    """The JSON code blocks of `text` that are queries: all but its request bodies."""
    bodies = body_files(text).values()
    blocks = re.findall(r"^```json\n(.*?)^```", text, re.DOTALL | re.MULTILINE)
    return [block for block in blocks if block not in bodies]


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


@pytest.fixture
def openapi(chile: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The OpenAPI document of the project of the skills' examples, `chile`, which serves
    combupy's built-in routes under `/api/`, as a new project does, time-series routes included.
    The document is read without a database: the application never connects to the one it is
    given."""
    monkeypatch.setenv("COMBUPY_DATABASE_URL", "postgresql+psycopg://combupy@localhost/chile")
    document = TestClient(get_asgi_application()).get(OPENAPI_PATH).json()
    assert isinstance(document, dict)
    return document


TIME_SERIES_ROUTES = {
    ("GET", "/api/tickers"),
    ("GET", "/api/tickers/{code}"),
    ("GET", "/api/tickers/{code}/series"),
    ("GET", "/api/series/{id}/points"),
    ("POST", "/api/tickers/{code}/values"),
}
"""The time-series routes of a project's application, which the query skill teaches: the list of
tickers, a ticker's definition, its series, one series' points, and the values route."""


def test_every_route_the_skills_name_is_one_the_openapi_document_describes(
    skills: dict[str, str], openapi: dict[str, Any]
) -> None:
    """Each route a skill names, as a method and a path (`GET /api/tickers/{code}`), a path under
    `/api/`, or a curl command's request, is an operation of the OpenAPI document of a project's
    application, and the query skill names each time-series route."""
    operations = {
        (method.upper(), path)
        for path, item in openapi["paths"].items()
        for method in item
        if method.upper() in HTTPMethod.__members__
    }
    named: set[tuple[str, str]] = set()
    for path, text in skills.items():
        for method, target in named_routes(text):
            found = {
                (operation, template)
                for operation, template in operations
                if method in {operation, None} and route_pattern(template).fullmatch(target)
            }
            assert found or (method, target) == ("GET", OPENAPI_PATH), (
                f"{path}: the OpenAPI document has no route {method or ''} {target}"
            )
            named |= found
    assert TIME_SERIES_ROUTES <= named


def test_every_query_parameter_the_skills_requests_give_is_one_their_route_takes(
    skills: dict[str, str], openapi: dict[str, Any]
) -> None:
    """Each query parameter of a curl command's request is one that its route's operation in the
    OpenAPI document takes, since a server ignores the ones it doesn't know. A route that takes
    an object parameter, as a ticker's series take their filters, takes any name."""
    given = 0
    for path, text in skills.items():
        for request in requests_in(text):
            parts = urlsplit(request.target)
            operation = operation_of(openapi, request.method, parts.path)
            taken = {
                parameter["name"]: parameter["schema"]
                for parameter in operation.get("parameters", [])
                if parameter["in"] == "query"
            }
            if any(schema.get("type") == "object" for schema in taken.values()):
                continue
            for name, _ in parse_qsl(parts.query, keep_blank_values=True):
                given += 1
                assert name in taken, f"{path}: {request.method} {parts.path} takes no {name}"
    assert given > 0


MEDIA_TYPE = r"\b(?:application|text)/[a-z0-9.+-]+"
"""A media type the skills may name, such as `text/csv`."""


def test_every_media_type_and_header_of_combupys_the_skills_name_is_the_openapi_documents(
    skills: dict[str, str], openapi: dict[str, Any]
) -> None:
    """Each media type a skill names, in its text or in a curl command's `Accept` or
    `Content-Type` header, is one that a route of the OpenAPI document takes or answers, and each
    header of combupy's own (`Combupy-Columns`) is one that a route answers."""
    media_types: set[str] = set()
    headers: set[str] = set()
    for item in openapi["paths"].values():
        for operation in item.values():
            media_types |= set(operation.get("requestBody", {}).get("content", {}))
            for response in operation["responses"].values():
                media_types |= set(response.get("content", {}))
                headers |= set(response.get("headers", {}))
    named = 0
    for path, text in skills.items():
        for media_type in re.findall(MEDIA_TYPE, text):
            named += 1
            assert media_type in media_types, f"{path}: no route takes or answers {media_type}"
        for header in re.findall(r"\bCombupy-[A-Za-z-]+", text):
            assert header in headers, f"{path}: no route answers the header {header}"
    assert named > 0


def operation_of(openapi: dict[str, Any], method: str, path: str) -> dict[str, Any]:
    """The operation of the OpenAPI document `openapi` that answers `method` on `path`."""
    for template, item in openapi["paths"].items():
        if method.lower() in item and route_pattern(template).fullmatch(path):
            operation = item[method.lower()]
            assert isinstance(operation, dict)
            return operation
    raise AssertionError(f"the OpenAPI document has no route {method} {path}")


def named_routes(text: str) -> Iterator[tuple[str | None, str]]:
    """The routes `text` names, as their method (None when it names none) and their path: each
    method followed by a path, each path under `/api/` elsewhere, and each curl command's
    request."""
    methods = "|".join(HTTPMethod.__members__)
    yield from re.findall(rf"\b({methods}) (/[^\s`?|]*)", text)
    without_methods = re.sub(rf"\b(?:{methods}) /\S*", "", strip_curl_commands(text))
    for target in re.findall(r"(?<![\w.:/])/api/[^\s`?|)]+", without_methods):
        yield None, target
    for request in requests_in(text):
        yield request.method, urlsplit(request.target).path


def route_pattern(template: str) -> re.Pattern[str]:
    """The paths of the OpenAPI path `template`, such as `/api/tickers/{code}`: each of its
    parameters is a path segment, or itself as the template writes it."""
    parts = re.split(r"(\{[^}]+\})", template)
    return re.compile(
        "".join("[^/]+" if part.startswith("{") else re.escape(part) for part in parts)
    )


@dataclasses.dataclass(frozen=True)
class Request:
    """An HTTP request that a skill shows as a curl command: its method, its target (the path
    and the query string), its headers, and its body."""

    method: str
    target: str
    headers: dict[str, str]
    body: str | None


CURL_OPTIONS = {
    "-H": "--header",
    "--header": "--header",
    "-d": "--data",
    "--data": "--data",
    "-o": "--output",
    "--output": "--output",
}
"""The curl options that the skills' curl commands may give, short and long, each by its long
name: a header of the request, its body, and the file the answer is written to."""


def requests_in(text: str) -> Iterator[Request]:
    """The requests of the curl commands of `text`. A body read from a file (`-d @query.json`) is
    the body file of that name that `text` shows (see `body_files`)."""
    bodies = body_files(text)
    for command in curl_commands(text):
        url = body = None
        headers: dict[str, str] = {}
        words = iter(shlex.split(command)[1:])
        for word in words:
            if not word.startswith("-"):
                assert url is None, f"{command}: two URLs"
                url = word
                continue
            option = CURL_OPTIONS.get(word)
            assert option, f"{command}: the skills' curl commands give no option {word}"
            value = next(words)
            if option == "--header":
                name, _, header = value.partition(":")
                headers[name.strip()] = header.strip()
            elif option == "--data" and value.startswith("@"):
                assert value[1:] in bodies, f"{command}: the skill shows no body {value[1:]}"
                body = bodies[value[1:]]
            elif option == "--data":
                body = value
        assert url, f"{command}: no URL"
        parts = urlsplit(url)
        target = parts.path + (f"?{parts.query}" if parts.query else "")
        yield Request("GET" if body is None else "POST", target, headers, body)


def curl_commands(text: str) -> list[str]:
    """The curl commands in the code blocks of `text`, each on one line."""
    blocks = re.findall(r"^```[^\n]*\n(.*?)^```", text, re.DOTALL | re.MULTILINE)
    lines = [line for block in blocks for line in block.replace("\\\n", " ").splitlines()]
    return [line for line in lines if line.startswith("curl ")]


def strip_curl_commands(text: str) -> str:
    """`text` without its curl commands, whose options are curl's."""
    return re.sub(r"^curl (?:.*\\\n)*.*$", "", text, flags=re.MULTILINE)


BODY_FILE = r"`([^`/\s]+\.json)`[^\n]*:\n\n```json\n(.*?)```"
"""A request body of the skills' examples: its file's name, then its JSON in a code block."""


def body_files(text: str) -> dict[str, str]:
    """The request bodies `text` shows, by the names of their files."""
    return dict(re.findall(BODY_FILE, text, re.DOTALL))


def test_every_request_body_the_skills_show_is_a_values_body_the_query_model_reads_for_its_ticker(
    skills: dict[str, str], chile: dict[str, str]
) -> None:
    """Each request body is sent to the values route of a ticker of the timeseries skill's
    examples, never states the fields the path and the query string give, and makes, with them,
    a query that states one fit operation for each of the ticker's dimensions."""
    tickers = {
        ticker.code: ticker for ticker in read_ticker_files("data").desired_tickers().tickers
    }
    catalog = combupy.registry.current().catalog
    sent = 0
    for path, text in skills.items():
        bodies = set(body_files(text).values())
        for request in requests_in(text):
            if request.body is None:
                continue
            sent += 1
            bodies.discard(request.body)
            query = query_of(request)
            assert query.ticker in tickers, f"{path}: {query.ticker} is no ticker of the examples"
            assert query.problems(tickers[query.ticker], catalog) == [], f"{path}: {request}"
        assert not bodies, f"{path}: no request sends {bodies}"
    assert sent > 0


LIQUID_FUELS = [
    {
        "power_plant": "cl.plant.nuble_solar",
        "fuel": fuel,
        "scenario": scenario,
        "ref_ts": f"2026-01-{day:02}T{hour:02}:00",
        "value": value,
    }
    for fuel, scenario, value in [
        ("diesel", "avg", 1.0),
        ("fuel_oil", "avg", 2.5),
        ("diesel", "p90", 4.0),
        ("coal", "avg", 100.0),
    ]
    for day in (1, 2)
    for hour in (0, 23)
]
"""Ñuble Solar's backup generation, which the query skill's example reads: diesel and fuel oil
in two scenarios (and coal, which it leaves out), at the start and the end of January 1 and 2,
2026."""


@pytest.mark.usefixtures("timeseries")
def test_the_query_skills_requests_answer_what_its_python_examples_read(
    skills: dict[str, str], chile: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    """On a database, in the project built from the skills, each request of the query skill
    answers, through the project's application, what the matching Python example reads: the
    definition of the example query's ticker `get_ticker`'s, the list of tickers, walked page by
    page, `tickers()`', and the values route the points of the query that the Python example
    reads, in each format it asks for. Its requests read each of the three."""
    assert main(["makemigrations", "-m", "Chile"]) == 0
    assert main(["migrate"]) == 0
    assert main(["apply", "--execute"]) == 0
    capsys.readouterr()
    loader: dict[str, object] = {}
    for block in python_blocks(skills["combupy-timeseries/points.md"]):
        exec(block, loader)
    combupy.timeseries.write_points("FPOWERGEN", LIQUID_FUELS)
    reader: dict[str, object] = {}
    for block in python_blocks(skills["combupy-query/SKILL.md"]):
        exec(block, reader)
    built, result = reader["built"], reader["result"]
    assert isinstance(built, QueryBuilder)
    assert isinstance(result, QueryResult)
    assert len(result.records) == 2  # The query's two days, January 1 and 2.
    client = TestClient(get_asgi_application())
    formats = set()
    read = set()
    for request in requests_in(skills["combupy-query/http.md"]):
        response = client.request(
            request.method, request.target, headers=request.headers, content=request.body
        )
        assert response.status_code == 200, f"{request}: {response.text}"
        path = urlsplit(request.target).path
        if request.method == "POST" and route_pattern("/api/tickers/{code}/values").fullmatch(path):
            assert query_of(request) == built.model, request
            assert decoded(response) == expected(as_json(result), response), request
            formats.add(response.headers["content-type"])
            read.add("points")
        elif path == f"/api/tickers/{built.model.ticker}":
            assert definition(response.json()) == definition_of(
                combupy.timeseries.get_ticker(built.model.ticker)
            )
            read.add("definition")
        elif path == "/api/tickers":
            assert codes_by_page(client, response) == [
                ticker.code for ticker in combupy.timeseries.tickers()
            ]
            read.add("tickers")
        else:
            pytest.fail(f"no Python example of the skill matches {request}")
    assert read == {"definition", "tickers", "points"}
    assert formats == {
        "application/json",
        "text/csv; charset=utf-8",
        "application/vnd.apache.parquet",
    }


def decoded(response: httpx2.Response) -> dict[str, Any]:
    """The names, columns and records of an answer of points, in the format it is in."""
    media_type = response.headers["content-type"]
    if media_type == "text/csv; charset=utf-8":
        return from_csv(response)
    if media_type == "application/vnd.apache.parquet":
        return from_parquet(response)
    if media_type == "application/vnd.apache.arrow.stream":
        return from_arrow_stream(response)
    answer = response.json()
    assert isinstance(answer, dict)
    return answer


def expected(answer: dict[str, Any], response: httpx2.Response) -> dict[str, Any]:
    """The JSON `answer` of a query, as `decoded` reads the `response` to it in its format."""
    media_type = response.headers["content-type"]
    if media_type == "text/csv; charset=utf-8":
        return as_csv(answer)
    if media_type in {"application/vnd.apache.parquet", "application/vnd.apache.arrow.stream"}:
        return as_arrow(answer)
    return answer


def definition(ticker: dict[str, Any]) -> tuple[object, ...]:
    """What the query skill's first step reads of a ticker's definition, answered as JSON: the
    kind of each dimension, by name, the value type and the time axis mode."""
    kinds = {dimension["name"]: dimension["kind"] for dimension in ticker["dimensions"]}
    return kinds, ticker["value_type"], ticker["time_axis_mode"]


def definition_of(ticker: combupy.timeseries.Ticker) -> tuple[object, ...]:
    """What `definition` reads, of a ticker's definition as Python reads it."""
    kinds = {dimension.name: dimension.kind for dimension in ticker.dimensions}
    return kinds, ticker.value_type, ticker.time_axis_mode


def codes_by_page(client: TestClient, response: httpx2.Response) -> list[str]:
    """The codes of the tickers of the list whose first page `response` is, walking its `next`
    links to the last page."""
    codes: list[str] = []
    while True:
        page = response.json()
        codes += [ticker["code"] for ticker in page["results"]]
        if page["next"] is None:
            return codes
        response = client.get(page["next"])
        assert response.status_code == 200, response.text


OUTSIDE_THE_BODY = {"ticker", "from", "until", "until_inclusive", "time_zone"}
"""The fields of the query model that the values route takes from its path and query string, and
its body can't state."""


def query_of(request: Request) -> Query:
    """The query a request to the values route states: its body, with the path's ticker, and the
    query string's range and time zone, as the route merges them."""
    parts = urlsplit(request.target)
    found = re.fullmatch(r"/api/tickers/([^/]+)/values", parts.path)
    assert found, f"{request.target} is not the values route"
    assert request.body is not None
    body = json.loads(request.body)
    assert isinstance(body, dict), request.body
    assert not body.keys() & OUTSIDE_THE_BODY, f"the body states {body.keys() & OUTSIDE_THE_BODY}"
    fields = {**body, "ticker": found[1]}
    for name, value in parse_qsl(parts.query):
        if name in {"from", "until"}:
            fields[name] = value
        elif name == "until_inclusive":
            fields[name] = value == "true"
        elif name == "tz":
            fields["time_zone"] = value
    return Query.model_validate(fields)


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
