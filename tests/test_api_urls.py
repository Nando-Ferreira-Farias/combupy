"""A project's `urls.py` decides where its routes are: a project developer includes combupy's
built-in routes under the prefix of their choice, and adds the project's own routes and views next
to them.

The test project's own routes are in `tests/testproject/urls.py`.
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


@pytest.mark.usefixtures("project_data")
def test_a_project_s_own_sync_and_async_views_answer_beside_the_built_in_routes(
    project_routes: TestClient,
) -> None:
    before = project_routes.get("/capacity", params={"site": "cl.site.s", "as_of": "2020-01-01"})
    after = project_routes.get("/capacity", params={"site": "cl.site.s", "as_of": "2021-01-01"})
    both = project_routes.post(
        "/capacities", json={"sites": ["cl.site.s", "cl.site.t"], "as_of": "2021-01-01"}
    )
    datasets = project_routes.get("/api/datasets")

    assert before.status_code == 200
    assert before.json() == {"key": "cl.site.s", "capacity_mw": "100"}
    assert after.json() == {"key": "cl.site.s", "capacity_mw": "130"}
    assert both.status_code == 200
    assert both.json() == {
        "results": [
            {"key": "cl.site.s", "capacity_mw": "130"},
            {"key": "cl.site.t", "capacity_mw": "20"},
        ]
    }
    assert datasets.status_code == 200


def test_a_sync_view_runs_in_the_threadpool_so_that_it_never_blocks_the_server(
    demo: Project,
) -> None:
    demo.write(
        "demo/urls.py",
        '''
        import asyncio

        from starlette.responses import PlainTextResponse

        from combupy.web.routing import route


        def where(request):
            """Where the view runs."""
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                return PlainTextResponse("in a thread of its own")
            return PlainTextResponse("in the server's event loop")


        urlpatterns = [route("/where", where)]
        ''',
    )
    client = TestClient(get_asgi_application())

    response = client.get("/where")

    assert response.text == "in a thread of its own"
