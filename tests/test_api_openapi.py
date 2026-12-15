"""The OpenAPI document: an API caller, or a client generator, reads at `/openapi.json` an
OpenAPI 3.1 document of every route the project serves, with the model of what each answers.
"""

from __future__ import annotations

from importlib.metadata import version
from typing import Any

from starlette.testclient import TestClient


def resolve(document: dict[str, Any], reference: dict[str, str]) -> dict[str, Any]:
    """The object a `$ref` in `document` points to."""
    target: Any = document
    for part in reference["$ref"].removeprefix("#/").split("/"):
        target = target[part]
    assert isinstance(target, dict)
    return target


def test_the_openapi_document_lists_the_catalog_routes_with_their_response_models(
    client: TestClient,
) -> None:
    response = client.get("/openapi.json")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    document = response.json()
    assert document["openapi"] == "3.1.0"
    assert document["info"] == {"title": "combupy", "version": version("combupy")}
    assert set(document["paths"]) == {"/api/entity-types", "/api/hierarchies", "/api/datasets"}
    for path, model, item in [
        ("/api/entity-types", "EntityTypes", "EntityType"),
        ("/api/hierarchies", "Hierarchies", "Hierarchy"),
        ("/api/datasets", "Datasets", "Dataset"),
    ]:
        assert set(document["paths"][path]) == {"get"}
        operation = document["paths"][path]["get"]
        assert operation["description"]
        content = operation["responses"]["200"]["content"]
        assert content == {
            "application/json": {"schema": {"$ref": f"#/components/schemas/{model}"}}
        }
        schema = resolve(document, content["application/json"]["schema"])
        assert set(schema["properties"]) == {"results", "next"}
        assert schema["properties"]["results"]["items"] == {"$ref": f"#/components/schemas/{item}"}


def test_the_openapi_document_describes_the_fields_of_each_response_model(
    client: TestClient,
) -> None:
    schemas = client.get("/openapi.json").json()["components"]["schemas"]

    assert set(schemas["EntityType"]["properties"]) == {"code", "name", "parent", "abstract"}
    assert set(schemas["Hierarchy"]["properties"]) == {"code", "name", "description", "rules"}
    assert set(schemas["Dataset"]["properties"]) == {
        "key",
        "kind",
        "priority",
        "timezone",
        "description",
    }
    assert schemas["Dataset"]["properties"]["priority"]["description"].startswith(
        "The dataset's priority"
    )


def test_every_route_may_answer_a_problem(client: TestClient) -> None:
    document = client.get("/openapi.json").json()

    for path, operations in document["paths"].items():
        for operation in operations.values():
            error = operation["responses"]["default"]["content"]
            assert error == {
                "application/problem+json": {"schema": {"$ref": "#/components/schemas/Problem"}}
            }, path
    problem = document["components"]["schemas"]["Problem"]
    assert set(problem["properties"]) == {"type", "title", "status", "detail", "errors"}
