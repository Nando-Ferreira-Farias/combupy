"""The OpenAPI document of the routes a web application serves: OpenAPI 3.1, at `/openapi.json`.

It is generated from the routes themselves, mounts included, so that it lists every route the
application serves and nothing else. Each operation (a route's method, `HEAD` left out) takes:

- its description from the view's docstring;
- the response model a route made with `combupy.web.routing.route` declares, as the JSON
  Schema of its `200` answer (Pydantic's, in serialization mode, under `components/schemas`);
- `combupy.web.problems.Problem` as its `default` answer, as any route may answer an error.

A route that leaves itself out of the schema (Starlette's `include_in_schema=False`) isn't listed.

To describe more of a route (its parameters, its request body), declare it on
`combupy.web.routing.ApiRoute`, then add it to the operation in `_operation`, and any model it
names to the components in `_models`.
"""

from __future__ import annotations

import inspect
from collections.abc import Iterator, Sequence
from http import HTTPStatus
from importlib.metadata import version
from typing import Any

from pydantic import BaseModel
from pydantic.json_schema import JsonSchemaValue, models_json_schema
from starlette.routing import BaseRoute, Mount, Route

from combupy.web.problems import PROBLEM_MEDIA_TYPE, Problem
from combupy.web.responses import JSON_MEDIA_TYPE
from combupy.web.routing import ApiRoute

OPENAPI_VERSION = "3.1.0"
SCHEMAS = "#/components/schemas/{model}"
"""Where the document's models are, for their `$ref`s."""

type References = dict[type[BaseModel], JsonSchemaValue]
"""The `$ref` of each model in the document's components."""


def openapi_document(routes: Sequence[BaseRoute]) -> dict[str, Any]:
    """The OpenAPI document of `routes`."""
    served = list(_served(routes))
    models = _models([route for _, route in served])
    keys, schemas = models_json_schema(
        [(model, "serialization") for model in models], ref_template=SCHEMAS
    )
    references = {model: keys[(model, "serialization")] for model in models}
    paths: dict[str, dict[str, Any]] = {}
    for path, route in served:
        for method in sorted((route.methods or set()) - {"HEAD"}):
            paths.setdefault(path, {})[method.lower()] = _operation(route, references)
    return {
        "openapi": OPENAPI_VERSION,
        "info": {"title": "combupy", "version": version("combupy")},
        "paths": paths,
        "components": {"schemas": schemas.get("$defs", {})},
    }


def _served(routes: Sequence[BaseRoute], prefix: str = "") -> Iterator[tuple[str, Route]]:
    """Each route of `routes` in the schema, with its full path (as OpenAPI writes paths)."""
    for route in routes:
        if isinstance(route, Mount):
            yield from _served(route.routes, prefix + route.path)
        elif isinstance(route, Route) and route.include_in_schema:
            yield prefix + route.path_format, route


def _models(routes: Sequence[Route]) -> list[type[BaseModel]]:
    """The models the document describes, each once: the routes' own, and `Problem`."""
    models: list[type[BaseModel]] = []
    for route in routes:
        if isinstance(route, ApiRoute) and route.response_model is not None:
            models.append(route.response_model)
    models.append(Problem)
    return list(dict.fromkeys(models))


def _operation(route: Route, references: References) -> dict[str, Any]:
    """The OpenAPI operation of one of `route`'s methods."""
    operation: dict[str, Any] = {}
    description = inspect.getdoc(route.endpoint)
    if description:
        operation["description"] = description
    ok: dict[str, Any] = {"description": HTTPStatus.OK.phrase}
    if isinstance(route, ApiRoute) and route.response_model is not None:
        ok["content"] = {JSON_MEDIA_TYPE: {"schema": references[route.response_model]}}
    operation["responses"] = {
        "200": ok,
        "default": {
            "description": "An error, as a problem details object (RFC 9457).",
            "content": {PROBLEM_MEDIA_TYPE: {"schema": references[Problem]}},
        },
    }
    return operation
