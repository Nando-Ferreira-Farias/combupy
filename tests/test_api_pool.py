"""Concurrent callers and the database's connection pool, which the operator sizes in settings.

A request that reads the database holds one of the pool's connections while it runs. A request
that finds every connection in use waits for one, up to DATABASE_POOL_TIMEOUT seconds, then gets a
503 problem.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack

import pytest
from starlette.testclient import TestClient

from combupy.registry import current
from combupy.web import get_asgi_application
from tests.support import Project

BUSY = "every connection to the database is in use: try again later"


@pytest.mark.usefixtures("project_data")
@pytest.mark.parametrize(
    ("size", "max_overflow", "in_use", "status"),
    [
        (1, 0, 1, 503),
        (2, 0, 1, 200),
        (1, 1, 1, 200),
        (1, 1, 2, 503),
    ],
)
def test_a_request_waits_for_a_free_connection_then_gets_a_503_problem(
    demo: Project,
    monkeypatch: pytest.MonkeyPatch,
    size: int,
    max_overflow: int,
    in_use: int,
    status: int,
) -> None:
    monkeypatch.setenv("COMBUPY_DATABASE_POOL_SIZE", str(size))
    monkeypatch.setenv("COMBUPY_DATABASE_POOL_MAX_OVERFLOW", str(max_overflow))
    monkeypatch.setenv("COMBUPY_DATABASE_POOL_TIMEOUT", "1")
    client = TestClient(get_asgi_application())

    with ExitStack() as stack:
        for _ in range(in_use):  # As other requests would, running at the same time.
            stack.enter_context(current().engine.connect())
        started = time.monotonic()
        response = client.get("/api/datasets")
        waited = time.monotonic() - started

    assert response.status_code == status
    if status == 503:
        assert response.headers["content-type"] == "application/problem+json"
        assert response.json() == {
            "type": "about:blank",
            "title": "Service Unavailable",
            "status": 503,
            "detail": BUSY,
            "errors": [{"detail": BUSY}],
        }
        assert 1 <= waited < 10  # DATABASE_POOL_TIMEOUT, not SQLAlchemy's 30 seconds.


@pytest.mark.usefixtures("project_data")
def test_concurrent_requests_beyond_the_pool_s_connections_are_all_served(
    demo: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COMBUPY_DATABASE_POOL_SIZE", "2")
    monkeypatch.setenv("COMBUPY_DATABASE_POOL_MAX_OVERFLOW", "1")
    callers = 12
    application = get_asgi_application()

    # One event loop for every request, as a server has.
    with TestClient(application) as client, ThreadPoolExecutor(callers) as executor:
        responses = list(executor.map(lambda _: client.get("/api/datasets"), range(callers * 2)))

    assert [response.status_code for response in responses] == [200] * callers * 2
    keys = [[result["key"] for result in response.json()["results"]] for response in responses]
    assert keys == [["cl.curated", "test.sample", "test.other"]] * callers * 2
