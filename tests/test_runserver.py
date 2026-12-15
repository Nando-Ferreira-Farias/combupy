"""`combupy runserver`: the development server of a project made by `startproject`.

The server runs as `combupy` does from a terminal, in a process of its own: it blocks until it is
stopped, and its reloader starts the process that serves by running the main module again, which
in process would be pytest's.
"""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx2
import pytest

from combupy.cli import main
from tests.support import Project, run

COMBUPY = Path(sys.executable).parent / "combupy"
"""The `combupy` script of the environment the tests run in."""

READY_TIMEOUT = 30.0
"""How long a server may take to start answering, or to stop, in seconds."""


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


@dataclass
class Server:
    """A running `combupy runserver`."""

    process: subprocess.Popen[str]
    url: str
    """The URL of the address it serves, without a trailing slash."""
    errors: Path
    """The file its standard error goes to, which uvicorn logs to."""

    def get(self, path: str) -> httpx2.Response:
        return httpx2.get(f"{self.url}{path}", timeout=5)

    def wait_until_answering(self, path: str = "/openapi.json") -> None:
        """Wait until the server answers a request for `path` with 200 OK."""
        deadline = time.monotonic() + READY_TIMEOUT
        while time.monotonic() < deadline:
            assert self.process.poll() is None, f"runserver exited:\n{self.errors.read_text()}"
            try:
                if self.get(path).status_code == 200:
                    return
            except httpx2.TransportError:  # Not serving yet, or reloading.
                pass
            time.sleep(0.1)
        pytest.fail(
            f"runserver didn't answer {path} in {READY_TIMEOUT} s:\n{self.errors.read_text()}"
        )

    def stop(self) -> tuple[int, str]:
        """Stop the server as Ctrl+C does, and return its exit code and what it printed to its
        standard output."""
        self.process.send_signal(signal.SIGINT)
        out, _ = self.process.communicate(timeout=READY_TIMEOUT)
        return self.process.returncode, out


@contextmanager
def runserver(root: Path, *arguments: str) -> Iterator[Server]:
    """Run `combupy runserver` from the project's root on a free port, with `arguments` after the
    address, until it answers. Whatever is still running is killed afterwards."""
    port = free_port()
    errors = root.parent / "runserver.err"
    with errors.open("w") as stderr:
        process = subprocess.Popen(
            [COMBUPY, "runserver", f"127.0.0.1:{port}", *arguments],
            cwd=root,
            stdout=subprocess.PIPE,
            stderr=stderr,
            text=True,
            start_new_session=True,  # So that the server's processes can be killed together.
        )
    try:
        server = Server(process, f"http://127.0.0.1:{port}", errors)
        server.wait_until_answering()
        yield server
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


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
    with runserver(plain_project.root) as server:
        before = server.get("/hello")
        # The server answering means its reloader has noted the files' times, which it compares
        # the edit's with.
        plain_project.write(
            "demo/urls.py",
            """
            from starlette.responses import PlainTextResponse

            from combupy.web.api import api_routes
            from combupy.web.routing import include, route


            def hello(request):
                return PlainTextResponse("Hello")


            urlpatterns = [include("/api", api_routes()), route("/hello", hello)]
            """,
        )
        server.wait_until_answering("/hello")
        after = server.get("/hello")

    assert before.status_code == 404
    assert after.text == "Hello"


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
