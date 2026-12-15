"""Calling the API from a web page on another origin (CORS): a browser on an origin that the
operator lists in CORS_ALLOWED_ORIGINS may call the API, preflight requests included. Any other
origin gets no CORS headers, and with the default setting no origin gets any.
"""

from __future__ import annotations

import httpx2
import pytest
from starlette.testclient import TestClient

from combupy.web import get_asgi_application
from tests.support import Project

DASHBOARD = "https://dashboard.example.com"
"""An origin the operator allows."""
ELSEWHERE = "https://elsewhere.example.com"
"""An origin the operator doesn't allow."""


@pytest.fixture
def allowed(demo: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    """Allow the dashboard's origin, and a local one. Ask for it before `client`."""
    monkeypatch.setenv("COMBUPY_CORS_ALLOWED_ORIGINS", f"{DASHBOARD}, http://localhost:3000")


def cors_headers(response: httpx2.Response) -> dict[str, str]:
    """The response's CORS headers, by lower-case name."""
    return {
        name: value
        for name, value in response.headers.items()
        if name.lower().startswith("access-control-")
    }


@pytest.mark.usefixtures("project_data", "allowed")
@pytest.mark.parametrize("origin", [DASHBOARD, "http://localhost:3000"])
def test_a_request_from_an_allowed_origin_gets_cors_headers(
    client: TestClient, origin: str
) -> None:
    response = client.get("/api/datasets", headers={"Origin": origin})

    assert response.status_code == 200
    assert cors_headers(response) == {"access-control-allow-origin": origin}


@pytest.mark.usefixtures("allowed")
@pytest.mark.parametrize(("method", "request_headers"), [("GET", None), ("POST", "content-type")])
def test_a_preflight_request_from_an_allowed_origin_gets_cors_headers(
    client: TestClient, method: str, request_headers: str | None
) -> None:
    headers = {"Origin": DASHBOARD, "Access-Control-Request-Method": method}
    if request_headers:
        headers["Access-Control-Request-Headers"] = request_headers

    response = client.options("/api/datasets", headers=headers)

    assert response.status_code == 200
    answered = cors_headers(response)
    assert answered["access-control-allow-origin"] == DASHBOARD
    assert method in answered["access-control-allow-methods"].split(", ")
    if request_headers:
        allowed_headers = answered["access-control-allow-headers"].lower().split(", ")
        assert request_headers in allowed_headers


@pytest.mark.usefixtures("project_data", "allowed")
def test_a_request_from_another_origin_gets_no_cors_headers(client: TestClient) -> None:
    response = client.get("/api/datasets", headers={"Origin": ELSEWHERE})

    assert response.status_code == 200
    assert cors_headers(response) == {}


@pytest.mark.usefixtures("allowed")
@pytest.mark.parametrize(("origin", "method"), [(ELSEWHERE, "GET"), (DASHBOARD, "DELETE")])
def test_a_preflight_request_that_cors_refuses_gets_no_cors_headers_and_a_problem(
    client: TestClient, origin: str, method: str
) -> None:
    headers = {"Origin": origin, "Access-Control-Request-Method": method}

    response = client.options("/api/datasets", headers=headers)

    assert cors_headers(response) == {}
    # As without CORS: the API's routes don't answer OPTIONS.
    assert response.status_code == 405
    assert response.headers["content-type"] == "application/problem+json"


@pytest.mark.usefixtures("project_data")
def test_by_default_no_origin_gets_cors_headers(client: TestClient) -> None:
    request = client.get("/api/datasets", headers={"Origin": DASHBOARD})
    preflight = client.options(
        "/api/datasets",
        headers={"Origin": DASHBOARD, "Access-Control-Request-Method": "GET"},
    )

    assert request.status_code == 200
    assert cors_headers(request) == {}
    assert preflight.status_code == 405
    assert cors_headers(preflight) == {}


@pytest.mark.usefixtures("allowed")
def test_an_error_answered_to_an_allowed_origin_has_cors_headers_so_its_page_can_read_it(
    demo: Project,
) -> None:
    demo.write(
        "demo/urls.py",
        """
        from combupy.web.routing import route

        def fire(request):
            raise RuntimeError("the plant caught fire")

        urlpatterns = [route("/fire", fire)]
        """,
    )
    client = TestClient(get_asgi_application())

    not_found = client.get("/nothing/here", headers={"Origin": DASHBOARD})
    failed = client.get("/fire", headers={"Origin": DASHBOARD})

    assert (not_found.status_code, failed.status_code) == (404, 500)
    for response in (not_found, failed):
        assert response.headers["content-type"] == "application/problem+json"
        assert cors_headers(response) == {"access-control-allow-origin": DASHBOARD}
