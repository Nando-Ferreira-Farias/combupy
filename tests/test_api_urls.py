"""A project's `urls.py` decides where its routes are: a project developer includes combupy's
built-in routes under the prefix of their choice.
"""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient

from combupy.registry import Registry
from combupy.web import get_asgi_application
from tests.support import Project


@pytest.mark.usefixtures("project_data")
def test_the_built_in_routes_are_served_under_the_prefix_urls_py_gives(
    demo: Project, registry: Registry
) -> None:
    demo.write(
        "demo/urls.py",
        """
        from combupy.web.api import api_routes
        from combupy.web.routing import include

        urlpatterns = [include("/registry/v1", api_routes())]
        """,
    )
    client = TestClient(get_asgi_application())

    entity_types = client.get("/registry/v1/entity-types")
    datasets = client.get("/registry/v1/datasets")
    elsewhere = client.get("/api/entity-types")

    assert entity_types.status_code == 200
    assert [result["code"] for result in entity_types.json()["results"]] == list(
        registry.catalog.entity_types
    )
    assert datasets.status_code == 200
    assert [result["key"] for result in datasets.json()["results"]] == [
        "cl.curated",
        "test.sample",
        "test.other",
    ]
    assert elsewhere.status_code == 404
    paths = set(client.get("/openapi.json").json()["paths"])
    assert all(path.startswith("/registry/v1/") for path in paths), paths
    assert paths >= {
        "/registry/v1/entity-types",
        "/registry/v1/hierarchies",
        "/registry/v1/datasets",
    }
