"""The WSGI application gives the same answers as the ASGI application: an operator's choice of
server never changes what a caller gets.

To check a new route's parity, add a request to `REQUESTS`.
"""

from __future__ import annotations

import httpx2
import pytest
from starlette.testclient import TestClient

REQUESTS = [
    ("GET", "/api/entity-types"),
    ("GET", "/api/hierarchies"),
    ("GET", "/api/datasets"),
    ("GET", "/api/entity-types/site/entities?as_of=2020-07-01"),
    ("GET", "/api/entity-types/admin_area/entities?as_of=2020-01-01&limit=2&tz=UTC"),
    ("GET", "/api/entity-types/plant/entities"),
    ("GET", "/api/entity-types/site/entities?as_of=soon&limit=0&cursor=x"),
    ("GET", "/api/entities/1?as_of=2020-07-01"),
    ("GET", "/api/entities/one"),
    ("GET", "/api/entities/1/claims?as_of=2020-07-01"),
    ("GET", "/api/entities/1/attribute-versions?as_of=2020-07-01&tz=UTC"),
    ("GET", "/api/entities/999999/attribute-versions"),
    ("GET", "/api/entities/1/ancestors?hierarchy=geo_admin&entity_type=region&as_of=2019-01-01"),
    ("GET", "/api/entities/1/descendants?hierarchy=geo_admin&as_of=2019-01-01"),
    ("GET", "/api/hierarchies/geo_admin/tree?as_of=2019-01-01"),
    ("GET", "/api/hierarchies/planets/tree"),
    ("GET", "/api/aliases/cl.cut/16101?as_of=2020-01-01"),
    ("GET", "/api/aliases/cl.cut/16101?as_of=2018-01-01"),
    ("GET", "/api/relations/supply/versions?as_of=2020-01-01&tz=UTC"),
    ("GET", "/api/relations/ownership/versions"),
    ("GET", "/api/relations/supply/versions?entity=m1&cursor=WzVd"),
    ("GET", "/api/plants"),
    ("POST", "/api/datasets"),
    ("GET", "/openapi.json"),
]
"""Requests to send to both applications, as (method, path). Reads state their as_of, as both
answers must read the same instant. No HEAD request: a WSGI server, not
the application, leaves out the body of a HEAD answer, and the test client's transport doesn't."""

HEADERS_THAT_MATTER = ("content-type", "content-length", "allow")


@pytest.mark.usefixtures("project_data")
@pytest.mark.parametrize(("method", "path"), REQUESTS)
def test_the_wsgi_application_answers_as_the_asgi_application(
    client: TestClient, wsgi_client: httpx2.Client, method: str, path: str
) -> None:
    asgi = client.request(method, path)

    wsgi = wsgi_client.request(method, path)

    assert wsgi.status_code == asgi.status_code
    for header in HEADERS_THAT_MATTER:
        assert wsgi.headers.get(header) == asgi.headers.get(header), header
    assert wsgi.content == asgi.content
