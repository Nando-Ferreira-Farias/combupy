"""The OpenAPI document: an API caller, a client generator or a coding agent reads at
`/openapi.json` an OpenAPI 3.1 document of every route the project serves, with the models of
what each reads and answers, and a description of each route, parameter and schema.

The document's check (`test_the_openapi_document_is_valid_openapi_3_1` and the two tests after
it) runs on the built-in routes, with time series off and on, and on a project's own routes. A
ticket that adds a route keeps it passing: describe the route in its view's docstring, each
parameter in its declaration, and each model and field in a docstring.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from importlib.metadata import version
from typing import Any

import pytest
from openapi_spec_validator import OpenAPIV31SpecValidator, validate
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response
from starlette.routing import BaseRoute, Mount, Route
from starlette.testclient import TestClient

from combupy.web.openapi import openapi_document

OPENAPI_PATH = "/openapi.json"
HTTP_METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
"""The keys of an OpenAPI path item that are operations."""


def resolve(document: dict[str, Any], reference: dict[str, str]) -> dict[str, Any]:
    """The object a `$ref` in `document` points to."""
    target: Any = document
    for part in reference["$ref"].removeprefix("#/").split("/"):
        target = target[part]
    assert isinstance(target, dict)
    return target


@pytest.fixture(
    params=["built-in routes", "built-in routes with time series on", "a project's own routes"]
)
def application(request: pytest.FixtureRequest) -> TestClient:
    """A client of an application whose OpenAPI document the check reads."""
    if request.param == "built-in routes with time series on":
        request.getfixturevalue("timeseries")  # Before the application is built.
    name = "project_routes" if request.param == "a project's own routes" else "client"
    client: TestClient = request.getfixturevalue(name)
    return client


def test_the_openapi_document_is_valid_openapi_3_1(application: TestClient) -> None:
    document = application.get(OPENAPI_PATH).json()

    validate(document, cls=OpenAPIV31SpecValidator)
    # The validator misses some references to nothing, such as one in a request body.
    assert list(unresolved_references(document, document)) == []


def test_the_openapi_document_lists_every_mounted_route(application: TestClient) -> None:
    document = application.get(OPENAPI_PATH).json()

    listed = {
        (method.upper(), path)
        for path, item in document["paths"].items()
        for method in item.keys() & HTTP_METHODS
    }
    assert isinstance(application.app, Starlette)
    assert listed == mounted(application.app.routes) - {("GET", OPENAPI_PATH)}


def test_every_route_parameter_and_schema_in_the_openapi_document_has_a_description(
    application: TestClient,
) -> None:
    document = application.get(OPENAPI_PATH).json()

    assert list(undescribed(document)) == []


def mounted(routes: Sequence[BaseRoute], prefix: str = "") -> set[tuple[str, str]]:
    """Each (method, path) that `routes` answer, `HEAD` left out, with paths as OpenAPI writes
    them. Every route counts, whether it leaves itself out of the schema or not."""
    answered: set[tuple[str, str]] = set()
    for route in routes:
        if isinstance(route, Mount):
            answered |= mounted(route.routes, prefix + route.path)
        else:
            assert isinstance(route, Route), f"the check doesn't know {route!r}"
            methods = (route.methods or set()) - {"HEAD"}
            answered |= {(method, prefix + route.path_format) for method in methods}
    return answered


def unresolved_references(document: dict[str, Any], value: object) -> Iterator[str]:
    """Each `$ref` in `value`, part of `document`, that points to nothing in `document`."""
    if isinstance(value, dict):
        reference = value.get("$ref")
        if isinstance(reference, str):
            try:
                resolve(document, {"$ref": reference})
            except (KeyError, AssertionError):
                yield reference
        for item in value.values():
            yield from unresolved_references(document, item)
    elif isinstance(value, list):
        for item in value:
            yield from unresolved_references(document, item)


def undescribed(document: dict[str, Any]) -> Iterator[str]:
    """Each operation, parameter, schema and property of a schema in `document` that has no
    description."""
    components = document.get("components", {})
    for path, item in document["paths"].items():
        for parameter in item.get("parameters", []):
            yield from _undescribed_parameter(document, parameter, path)
        for method in item.keys() & HTTP_METHODS:
            operation = item[method]
            where = f"{method.upper()} {path}"
            if not _described(operation):
                yield where
            for parameter in operation.get("parameters", []):
                yield from _undescribed_parameter(document, parameter, where)
    for name, parameter in components.get("parameters", {}).items():
        yield from _undescribed_parameter(document, parameter, f"components/parameters/{name}")
    for name, schema in components.get("schemas", {}).items():
        if not _described(schema):
            yield f"schema {name}"
        for property_name, property_schema in schema.get("properties", {}).items():
            if not _described(property_schema):
                yield f"{property_name} of schema {name}"


def _undescribed_parameter(
    document: dict[str, Any], parameter: dict[str, Any], where: str
) -> Iterator[str]:
    if "$ref" in parameter:
        parameter = resolve(document, parameter)
    if not _described(parameter):
        yield f"parameter {parameter['name']} of {where}"


def _described(value: dict[str, Any]) -> bool:
    description = value.get("description")
    return isinstance(description, str) and bool(description.strip())


def test_the_openapi_document_lists_the_catalog_routes_with_their_response_models(
    client: TestClient,
) -> None:
    response = client.get("/openapi.json")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    document = response.json()
    assert document["openapi"] == "3.1.0"
    assert document["info"] == {"title": "combupy", "version": version("combupy")}
    assert set(document["paths"]) >= {"/api/entity-types", "/api/hierarchies", "/api/datasets"}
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


def test_the_entity_routes_are_described_with_their_parameters_and_response_models(
    client: TestClient,
) -> None:
    document = client.get("/openapi.json").json()

    assert set(document["paths"]) >= {"/api/entity-types/{code}/entities", "/api/entities/{id}"}
    listing = document["paths"]["/api/entity-types/{code}/entities"]["get"]
    one = document["paths"]["/api/entities/{id}"]["get"]
    assert listing["description"]
    assert one["description"]
    assert listing["responses"]["200"]["content"] == {
        "application/json": {"schema": {"$ref": "#/components/schemas/Entities"}}
    }
    assert one["responses"]["200"]["content"] == {
        "application/json": {"schema": {"$ref": "#/components/schemas/Entity"}}
    }
    parameters = {parameter["name"]: parameter for parameter in listing["parameters"]}
    assert set(parameters) == {"code", "key", "as_of", "tz", "cursor", "limit"}
    assert {
        name: (parameter["in"], parameter["required"]) for name, parameter in parameters.items()
    } == {
        "code": ("path", True),
        "key": ("query", False),
        "as_of": ("query", False),
        "tz": ("query", False),
        "cursor": ("query", False),
        "limit": ("query", False),
    }
    assert all(parameter["description"] for parameter in parameters.values())
    assert parameters["limit"]["schema"] == {
        "type": "integer",
        "minimum": 1,
        "maximum": 1000,
        "default": 100,
    }
    for name in ("code", "key", "as_of", "tz", "cursor"):
        assert parameters[name]["schema"] == {"type": "string"}, name
    assert [(p["name"], p["in"], p["required"], p["schema"]) for p in one["parameters"]] == [
        ("id", "path", True, {"type": "integer"}),
        ("tz", "query", False, {"type": "string"}),
        ("as_of", "query", False, {"type": "string"}),
    ]


def test_the_openapi_document_describes_an_entity(client: TestClient) -> None:
    schemas = client.get("/openapi.json").json()["components"]["schemas"]

    entity = schemas["Entity"]
    assert set(entity["properties"]) == {"id", "key", "type", "name", "lifetime", "attributes"}
    assert all(field["description"] for field in entity["properties"].values())
    assert set(schemas["Period"]["properties"]) == {"from", "to"}


def test_a_project_route_with_declared_request_and_response_models_appears_with_their_schemas(
    project_routes: TestClient,
) -> None:
    document = project_routes.get("/openapi.json").json()

    operation = document["paths"]["/capacities"]["post"]
    assert operation["description"] == (
        "The capacities of the sites a request names, at the as-of instant it gives."
    )
    assert operation["requestBody"] == {
        "required": True,
        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Sites"}}},
    }
    assert operation["responses"]["200"]["content"] == {
        "application/json": {"schema": {"$ref": "#/components/schemas/Capacities"}}
    }
    schemas = document["components"]["schemas"]
    assert schemas["Sites"]["required"] == ["sites", "as_of"]
    assert schemas["Sites"]["properties"]["sites"]["items"] == {"type": "string"}
    assert schemas["Capacities"]["properties"]["results"]["items"] == {
        "$ref": "#/components/schemas/Capacity"
    }
    assert set(schemas["Capacity"]["properties"]) == {"key", "capacity_mw"}


def test_a_project_route_declared_without_models_appears_with_no_schema(
    project_routes: TestClient,
) -> None:
    document = project_routes.get("/openapi.json").json()

    operation = document["paths"]["/capacity"]["get"]
    assert operation["description"] == (
        "The capacity of the site whose key is `site`, at the as-of instant `as_of`."
    )
    assert "requestBody" not in operation
    assert operation["responses"]["200"] == {"description": "OK"}


def test_a_starlette_route_appears_with_its_view_s_description_and_no_schema() -> None:
    def health(request: Request) -> Response:
        """Whether the server answers."""
        return PlainTextResponse("ok")

    routes = [
        Route("/health", health),
        Mount("/v1", routes=[Route("/items/{id:int}", health, methods=["GET", "POST"])]),
    ]

    document = openapi_document(routes)

    assert set(document["paths"]) == {"/health", "/v1/items/{id}"}
    assert set(document["paths"]["/v1/items/{id}"]) == {"get", "post"}
    operation = document["paths"]["/health"]["get"]
    assert operation["description"] == "Whether the server answers."
    assert operation["responses"]["200"] == {"description": "OK"}
    assert "parameters" not in operation
    assert "requestBody" not in operation
    assert set(document["components"]["schemas"]) == {"Problem", "ProblemItem"}
