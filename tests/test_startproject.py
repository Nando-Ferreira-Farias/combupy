from __future__ import annotations

import importlib
import sys
import tomllib
from importlib.metadata import version

import httpx2
import pytest
from starlette.testclient import TestClient

from combupy.cli import main
from combupy.conf import SETTINGS, load_settings
from tests.support import Project


def test_combupy_runs_inside_a_new_project_with_its_settings_found(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert main(["startproject", "demo"]) == 0
    monkeypatch.chdir(project.root / "demo")

    exit_code = main(["--help"])

    assert exit_code == 0
    settings = load_settings()
    assert settings.root == project.root / "demo"
    assert [module.__name__ for module in settings.import_models()] == ["demo.models"]
    assert settings.DATA_DIR.is_dir()
    assert settings.MIGRATIONS_DIR.is_dir()


def test_a_new_project_s_settings_module_writes_every_setting_but_the_database_url_at_its_default(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    defaults = load_settings()
    assert main(["startproject", "demo"]) == 0
    monkeypatch.chdir(project.root / "demo")

    settings = load_settings()
    module = importlib.import_module("demo.settings")

    written = {name for name in vars(module) if name.isupper()}
    assert written == {setting.name for setting in SETTINGS} - {"DATABASE_URL"}
    for name in written - {"MODELS", "DATA_DIR", "MIGRATIONS_DIR", "ROOT_URLCONF"}:
        assert getattr(settings, name) == getattr(defaults, name), name
    assert settings.ROOT_URLCONF == "demo.urls"


def test_a_new_project_depends_on_combupy_with_its_http_api(project: Project) -> None:
    """So that installing the project, as a deployment does, installs what `runserver` and its
    server files need."""
    assert main(["startproject", "demo"]) == 0

    with (project.root / "demo" / "pyproject.toml").open("rb") as file:
        dependencies = tomllib.load(file)["project"]["dependencies"]

    assert dependencies == [f"combupy[api]>={version('combupy')}"]


def test_a_new_project_s_server_files_import_and_serve_the_built_in_routes(
    demo: Project,
) -> None:
    package = demo.root / "demo"
    assert {"urls.py", "asgi.py", "wsgi.py"} <= {path.name for path in package.iterdir()}
    # As a server run from the project's root has it. The `project` fixture restores the path.
    sys.path.insert(0, str(demo.root))

    urls = importlib.import_module("demo.urls")
    asgi = importlib.import_module("demo.asgi")
    wsgi = importlib.import_module("demo.wsgi")

    assert urls.urlpatterns
    served = TestClient(asgi.application).get("/openapi.json")
    transport = httpx2.WSGITransport(app=wsgi.application)
    with httpx2.Client(transport=transport, base_url="http://testserver") as client:
        served_through_wsgi = client.get("/openapi.json")
    for response in (served, served_through_wsgi):
        assert response.status_code == 200
        assert "/api/datasets" in response.json()["paths"]


def test_startproject_s_help_names_what_it_writes(
    project: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["help", "startproject"])

    assert exit_code == 0
    help_text = " ".join(capsys.readouterr().out.split())
    for written in ["settings module", "models package", "urls.py", "asgi.py", "wsgi.py", "skills"]:
        assert written in help_text, written


def test_startproject_writes_the_project_into_the_directory_given(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project.root / "site").mkdir()

    assert main(["startproject", "demo", "site"]) == 0

    monkeypatch.chdir(project.root / "site")
    settings = load_settings()
    assert settings.root == project.root / "site"
    assert settings.MODELS == ("demo.models",)


def test_startproject_runs_where_the_settings_are_broken(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COMBUPY_SETTINGS_MODULE", "another_project.settings")

    exit_code = main(["startproject", "demo"])

    assert exit_code == 0


@pytest.mark.parametrize(
    ("argv", "directory"),
    [(["startproject", "demo"], "demo"), (["startproject", "demo", "site"], "site")],
)
def test_startproject_refuses_to_write_into_a_non_empty_directory(
    project: Project, capsys: pytest.CaptureFixture[str], argv: list[str], directory: str
) -> None:
    project.write(f"{directory}/notes.txt", "Keep me.\n")

    exit_code = main(argv)

    assert exit_code == 2
    assert capsys.readouterr().err == f"combupy: error: the directory {directory} is not empty\n"
    assert [path.name for path in (project.root / directory).iterdir()] == ["notes.txt"]


def test_startproject_refuses_to_write_over_a_file(
    project: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    project.write("demo", "Keep me.\n")

    exit_code = main(["startproject", "demo"])

    assert exit_code == 2
    assert capsys.readouterr().err == "combupy: error: demo is not a directory\n"
    assert (project.root / "demo").read_text() == "Keep me.\n"


@pytest.mark.parametrize(
    ("name", "problem"),
    [
        ("my-project", "it must be a valid Python package name"),
        ("class", "it must be a valid Python package name"),
        ("json", "it is the name of an existing Python module"),
    ],
)
def test_startproject_refuses_a_name_its_package_cannot_take(
    project: Project, capsys: pytest.CaptureFixture[str], name: str, problem: str
) -> None:
    exit_code = main(["startproject", name])

    assert exit_code == 2
    assert capsys.readouterr().err == f"combupy: error: {name!r} cannot name a project: {problem}\n"
    assert list(project.root.iterdir()) == []
