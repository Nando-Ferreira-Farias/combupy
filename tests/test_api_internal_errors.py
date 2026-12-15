"""Unexpected errors over HTTP: an API caller gets a 500 problem that says only that an internal
error happened, unless the operator turns DEBUG on, when it shows the exception and its traceback.
The operator finds the error in the server's log either way.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

import httpx2
import pytest
from starlette.testclient import TestClient

from combupy.web import get_asgi_application, get_wsgi_application
from tests.support import Project

FAILING_URLS = """
    from combupy.web.routing import route

    def fire(request):
        raise RuntimeError("the plant caught fire")

    urlpatterns = [route("/fire", fire)]
"""
"""A project's `urls.py` with a route whose view fails unexpectedly."""


def asgi_client() -> httpx2.Client:
    return TestClient(get_asgi_application())


def wsgi_client() -> httpx2.Client:
    transport = httpx2.WSGITransport(app=get_wsgi_application())
    return httpx2.Client(transport=transport, base_url="http://testserver")


CLIENTS = [asgi_client, wsgi_client]
"""HTTP clients of the project's ASGI and WSGI applications, each built when called."""


@pytest.mark.parametrize("make_client", CLIENTS)
def test_an_unexpected_error_answers_a_500_problem_without_internal_details(
    demo: Project, make_client: Callable[[], httpx2.Client]
) -> None:
    demo.write("demo/urls.py", FAILING_URLS)
    client = make_client()

    response = client.get("/fire")

    assert response.status_code == 500
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json() == {
        "type": "about:blank",
        "title": "Internal Server Error",
        "status": 500,
        "detail": "an internal error happened",
        "errors": [{"detail": "an internal error happened"}],
    }


@pytest.mark.parametrize("make_client", CLIENTS)
def test_with_debug_on_a_500_problem_shows_the_exception_and_its_traceback(
    demo: Project, monkeypatch: pytest.MonkeyPatch, make_client: Callable[[], httpx2.Client]
) -> None:
    demo.write("demo/urls.py", FAILING_URLS)
    monkeypatch.setenv("COMBUPY_DEBUG", "true")
    client = make_client()

    response = client.get("/fire")

    assert response.status_code == 500
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert body["detail"] == "an internal error happened"
    assert body["errors"] == [{"detail": "an internal error happened"}]
    assert body["exception"] == "RuntimeError: the plant caught fire"
    traceback = body["traceback"]
    assert traceback[0] == "Traceback (most recent call last):"
    assert any(line.endswith('demo/urls.py", line 4, in fire') for line in traceback)
    assert traceback[-1] == "RuntimeError: the plant caught fire"


@pytest.mark.parametrize("make_client", CLIENTS)
def test_an_unexpected_error_is_logged_with_its_traceback(
    demo: Project, caplog: pytest.LogCaptureFixture, make_client: Callable[[], httpx2.Client]
) -> None:
    demo.write("demo/urls.py", FAILING_URLS)
    client = make_client()

    with caplog.at_level(logging.ERROR, logger="combupy.web"):
        client.get("/fire", params={"at": "noon"})

    [record] = [record for record in caplog.records if record.name == "combupy.web"]
    assert record.levelno == logging.ERROR
    assert record.getMessage() == "an internal error happened answering GET /fire?at=noon"
    assert record.exc_info is not None
    assert repr(record.exc_info[1]) == "RuntimeError('the plant caught fire')"
