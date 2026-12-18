"""`combupy runserver`: the development server of a project made by `startproject`.

The server runs as `combupy` does from a terminal, in a process of its own: it blocks until it is
stopped, and its reloader starts the process that serves by running the main module again, which
in process would be pytest's.
"""

from __future__ import annotations

import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from combupy.cli import main
from tests.servers import READY_TIMEOUT, Server, free_port, serving
from tests.support import Project, run

COMBUPY = Path(sys.executable).parent / "combupy"
"""The `combupy` script of the environment the tests run in."""


@pytest.fixture
def new_project(project: Project, monkeypatch: pytest.MonkeyPatch) -> Project:
    """A project made by `startproject demo`, run from its directory, with no database."""
    assert main(["startproject", "demo"]) == 0
    monkeypatch.chdir(project.root / "demo")
    return Project(project.root / "demo")


@pytest.mark.parametrize(
    "address",
    ["localhost", "localhost:http", "localhost:8²", ":8000", "localhost:70000", "::1:8000"],
)
def test_a_malformed_address_is_a_usage_error_naming_the_expected_form(
    new_project: Project, capsys: pytest.CaptureFixture[str], address: str
) -> None:
    exit_code, out, err = run(["runserver", address], capsys)

    assert (exit_code, out) == (2, "")
    assert err == (
        f"combupy: error: {address!r} is not an address to serve at: give HOST:PORT, such as"
        " 127.0.0.1:8000\n"
    )


@pytest.mark.parametrize(
    ("hidden", "missing"),
    [
        (["uvicorn"], "uvicorn, which is"),
        (["starlette"], "Starlette, which is"),
        (
            ["uvicorn", "starlette", "a2wsgi", "pydantic"],
            "uvicorn, Starlette, a2wsgi and Pydantic, which are",
        ),
    ],
)
def test_without_combupy_api_it_is_a_usage_error_saying_to_install_it(
    new_project: Project,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    hidden: list[str],
    missing: str,
) -> None:
    for module in hidden:
        monkeypatch.setitem(sys.modules, module, None)  # As if it weren't installed.

    exit_code, out, err = run(["runserver"], capsys)

    assert (exit_code, out) == (2, "")
    assert err == (
        f"combupy: error: the development server needs {missing} missing: install combupy[api]\n"
    )


@contextmanager
def runserver(root: Path, *arguments: str) -> Iterator[Server]:
    """Run `combupy runserver` from the project's root on a free port, with `arguments` after the
    address, until it answers. Whatever is still running is killed afterwards."""
    port = free_port()
    with serving(
        [COMBUPY, "runserver", f"127.0.0.1:{port}", *arguments],
        url=f"http://127.0.0.1:{port}",
        cwd=root,
        output=root.parent / "runserver.out",
    ) as server:
        yield server


def test_it_serves_the_project_s_openapi_document_until_stopped(plain_project: Project) -> None:
    with runserver(plain_project.root) as server:
        document = server.get("/openapi.json")
        exit_code, _ = server.stop()

    assert document.status_code == 200
    assert "/api/datasets" in document.json()["paths"]
    assert exit_code == 0


def test_it_prints_the_address_it_serves_and_the_openapi_document_s_url(
    plain_project: Project,
) -> None:
    with runserver(plain_project.root) as server:
        _, out = server.stop()

    assert out.splitlines()[:2] == [
        f"Serving the project at {server.url}/",
        f"OpenAPI document: {server.url}/openapi.json",
    ]


def test_changing_the_project_s_code_reloads_the_server(plain_project: Project) -> None:
    hello = """
        from starlette.responses import PlainTextResponse

        from combupy.web.api import api_routes
        from combupy.web.routing import include, route


        def hello(request):
            return PlainTextResponse("Hello")


        urlpatterns = [include("/api", api_routes()), route("/hello", hello)]
        """

    with runserver(plain_project.root) as server:
        before = server.get("/hello")
        edited_until_answering(server, plain_project, "demo/urls.py", hello, "/hello")
        after = server.get("/hello")

    assert before.status_code == 404
    assert after.text == "Hello"


def edited_until_answering(
    server: Server, project: Project, path: str, text: str, answering: str
) -> None:
    """Write `text` to the project's file `path` until the server answers `answering`.

    uvicorn's reloader notes the files' times at its first look, a moment after it starts the
    server, and then looks for later ones: an edit made before that first look is missed, until
    the file is written again."""
    deadline = time.monotonic() + READY_TIMEOUT
    while True:
        project.write(path, text)
        try:
            server.wait_until_answering(answering, timeout=1.0)
            return
        except AssertionError:
            if time.monotonic() > deadline or server.process.poll() is not None:
                raise


def test_it_serves_the_application_of_the_project_s_asgi_py(plain_project: Project) -> None:
    plain_project.write(
        "demo/asgi.py",
        """
        from starlette.responses import PlainTextResponse

        from combupy.web import get_asgi_application

        api = get_asgi_application()


        async def application(scope, receive, send):
            if scope["type"] == "http" and scope["path"] == "/edited":
                await PlainTextResponse("Edited by hand")(scope, receive, send)
            else:
                await api(scope, receive, send)
        """,
    )

    with runserver(plain_project.root) as server:
        edited = server.get("/edited")
        document = server.get("/openapi.json")

    assert edited.text == "Edited by hand"
    assert document.status_code == 200


def test_a_project_without_an_asgi_py_is_a_usage_error(plain_project: Project) -> None:
    (plain_project.root / "demo" / "asgi.py").unlink()

    finished = subprocess.run(
        [COMBUPY, "runserver", f"127.0.0.1:{free_port()}"],
        cwd=plain_project.root,
        capture_output=True,
        text=True,
        timeout=READY_TIMEOUT,
    )

    assert (finished.returncode, finished.stdout) == (2, "")
    assert finished.stderr == (
        "combupy: error: runserver serves the application of demo.asgi, which the project lacks:"
        " write demo/asgi.py as startproject does\n"
    )


def test_it_serves_the_project_with_the_settings_module_given(plain_project: Project) -> None:
    plain_project.write("demo/other_settings.py", 'ROOT_URLCONF = "demo.other_urls"\n')
    plain_project.write(
        "demo/other_urls.py",
        """
        from combupy.web.api import api_routes
        from combupy.web.routing import include

        urlpatterns = [include("/v1", api_routes())]
        """,
    )

    with runserver(plain_project.root, "--settings", "demo.other_settings") as server:
        document = server.get("/openapi.json")

    assert "/v1/datasets" in document.json()["paths"]


def test_an_address_in_use_is_a_usage_error(plain_project: Project) -> None:
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        address = f"127.0.0.1:{taken.getsockname()[1]}"

        finished = subprocess.run(
            [COMBUPY, "runserver", address],
            cwd=plain_project.root,
            capture_output=True,
            text=True,
            timeout=READY_TIMEOUT,
        )

    assert finished.returncode == 2
    assert finished.stderr.endswith(
        f"combupy: error: cannot serve at {address} (uvicorn says why above)\n"
    )
