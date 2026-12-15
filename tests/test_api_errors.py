"""Errors over HTTP: an API caller gets every error as a problem details object (RFC 9457), as
`application/problem+json`, with each problem in its `errors` list.
"""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient


@pytest.mark.parametrize("path", ["/api/plants", "/nothing/here", "/api/entity-types/site/x"])
def test_an_unknown_route_is_not_found(client: TestClient, path: str) -> None:
    response = client.get(path)

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json() == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
        "detail": f"no route matches {path}",
        "errors": [{"detail": f"no route matches {path}"}],
    }


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
@pytest.mark.parametrize("path", ["/api/entity-types", "/api/hierarchies", "/api/datasets"])
def test_the_api_is_read_only(client: TestClient, method: str, path: str) -> None:
    response = client.request(method, path)

    assert response.status_code == 405
    assert response.headers["content-type"] == "application/problem+json"
    assert sorted(response.headers["allow"].split(", ")) == ["GET", "HEAD"]
    detail = f"{method} is not allowed on {path}, which allows GET and HEAD"
    assert response.json() == {
        "type": "about:blank",
        "title": "Method Not Allowed",
        "status": 405,
        "detail": detail,
        "errors": [{"detail": detail}],
    }
