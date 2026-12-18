"""The OpenAPI document of the routes a web application serves: OpenAPI 3.1, at `/openapi.json`.

It is generated from the routes themselves, mounts included, so that it lists every route the
application serves and nothing else. Each operation (a route's method, `HEAD` left out) takes:

- its description from the view's docstring;
- the path and query parameters of the model a route made with `combupy.web.routing.route`
  declares (`combupy.web.parameters`), each with its field's description;
- the request model a route made with `combupy.web.routing.route` declares, as the JSON Schema
  of its JSON request body (Pydantic's, in validation mode, under `components/schemas`);
- the response model it declares, as the JSON Schema of its `200` answer (in serialization
  mode);
- the formats it declares (`combupy.web.formats`): the media type of each among its `200`
  answer's, with the headers they answer, and the `format` parameter that chooses one;
- `combupy.web.problems.Problem` as its `default` answer, as any route may answer an error.

A route that leaves itself out of the schema (Starlette's `include_in_schema=False`) isn't listed.

Every route, parameter and schema of the built-in routes has a description, in GLOSSARY.md's
terms, for callers and coding agents, and so that the docs' HTTP reference can be generated from
the document. A model's description is its docstring, and a field's is its docstring (with
`use_attribute_docstrings`, as `combupy.web.responses.ResponseModel` sets) or its
`Field(description=...)`. Pydantic makes a schema of each type alias (`type Kind = ...`) too,
which has a description only from a `Field` in its `Annotated` value, or, for an alias of the
Python API's that the web layer wraps, from `combupy.web.responses.Described`.

To describe more of a route, declare it on `combupy.web.routing.ApiRoute`, then add it to the
operation in `_operation`, and any model it names to the components in `_models`.
"""

from __future__ import annotations

import inspect
from collections.abc import Iterator, Sequence
from http import HTTPStatus
from importlib.metadata import version
from typing import Any

from pydantic import BaseModel
from pydantic.json_schema import JsonSchemaMode, JsonSchemaValue, models_json_schema
from starlette.routing import BaseRoute, Mount, Route

from combupy.text import listed
from combupy.web.formats import Format
from combupy.web.parameters import FORMAT_PARAMETER, Parameters
from combupy.web.problems import PROBLEM_MEDIA_TYPE, Problem
from combupy.web.responses import JSON_MEDIA_TYPE
from combupy.web.routing import ApiRoute

OPENAPI_VERSION = "3.1.0"
SCHEMAS = "#/components/schemas/{model}"
"""Where the document's models are, for their `$ref`s."""

type Use = tuple[type[BaseModel], JsonSchemaMode]
"""A model as the document uses it: as a request body ("validation") or as an answer
("serialization")."""
type References = dict[Use, JsonSchemaValue]
"""The `$ref` of each use of a model in the document's components."""


def openapi_document(routes: Sequence[BaseRoute]) -> dict[str, Any]:
    """The OpenAPI document of `routes`."""
    served = list(_served(routes))
    uses = _models([route for _, route in served])
    keys, schemas = models_json_schema(uses, ref_template=SCHEMAS)
    references: References = {use: keys[use] for use in uses}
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


def _served(routes: Sequence[BaseRoute], prefix: str = "") -> Iterator[tuple[str, ApiRoute]]:
    """Each route of `routes` in the schema, with its full path (as OpenAPI writes paths)."""
    for route in routes:
        if isinstance(route, Mount):
            yield from _served(route.routes, prefix + route.path)
        elif isinstance(route, Route) and route.include_in_schema:
            yield prefix + route.path_format, _described(route)


def _described(route: Route) -> ApiRoute:
    """`route` as the document describes it: itself, when it is an `ApiRoute`; Starlette's own
    route as an `ApiRoute` that declares nothing, at its path, with its view. The one place that
    tells the two apart."""
    if isinstance(route, ApiRoute):
        return route
    return ApiRoute(
        route.path,
        route.endpoint,
        methods=route.methods or (),
        name=route.name,
        request_model=None,
        response_model=None,
    )


def _models(routes: Sequence[ApiRoute]) -> list[Use]:
    """The models the document describes, each use once: the routes' own, and `Problem`."""
    uses: list[Use] = []
    for route in routes:
        if route.request_model is not None:
            uses.append((route.request_model, "validation"))
        if route.response_model is not None:
            uses.append((route.response_model, "serialization"))
    uses.append((Problem, "serialization"))
    return list(dict.fromkeys(uses))


def _operation(route: ApiRoute, references: References) -> dict[str, Any]:
    """The OpenAPI operation of one of `route`'s methods."""
    operation: dict[str, Any] = {}
    description = inspect.getdoc(route.endpoint)
    if description:
        operation["description"] = description
    if route.parameters is not None:
        operation["parameters"] = _parameters(route, route.parameters)
    ok: dict[str, Any] = {"description": HTTPStatus.OK.phrase}
    if route.response_model is not None:
        ok["content"] = {
            JSON_MEDIA_TYPE: {"schema": references[(route.response_model, "serialization")]}
        }
    if route.formats:
        operation.setdefault("parameters", []).append(_format_parameter(route.formats))
        described = ok.get("content", {})  # JSON's, by the response model.
        ok["content"] = {
            format.media_type: described.get(format.media_type, {"schema": _format_schema(format)})
            for format in route.formats
        }
        headers = {name: text for format in route.formats for name, text in format.headers.items()}
        if headers:
            ok["headers"] = {
                name: {"description": text, "schema": {"type": "string"}}
                for name, text in headers.items()
            }
    operation["responses"] = {
        "200": ok,
        "default": {
            "description": "An error, as a problem details object (RFC 9457).",
            "content": {PROBLEM_MEDIA_TYPE: {"schema": references[(Problem, "serialization")]}},
        },
    }
    if route.request_model is not None:
        operation["requestBody"] = _request_body(route.request_model, references)
    return operation


def _parameters(route: Route, model: type[Parameters]) -> list[dict[str, Any]]:
    """The OpenAPI parameters of `route`, which `model` declares: those its path names are path
    parameters, which are required and come first, and the others are query parameters."""
    schema = model.model_json_schema(ref_template=SCHEMAS)
    required = set(schema.get("required", ()))
    parameters = []
    for name, field in schema["properties"].items():
        in_path = name in route.param_convertors
        field_schema = {
            key: value for key, value in field.items() if key not in ("title", "description")
        }
        # A parameter is left out, never null.
        if field_schema.get("default", ...) is None:
            del field_schema["default"]
        if {"type": "null"} in field_schema.get("anyOf", ()):
            others = [part for part in field_schema.pop("anyOf") if part != {"type": "null"}]
            field_schema = {
                **(others[0] if len(others) == 1 else {"anyOf": others}),
                **field_schema,
            }
        parameter = {
            "name": name,
            "in": "path" if in_path else "query",
            "required": in_path or name in required,
            "schema": field_schema,
        }
        if "description" in field:
            parameter["description"] = field["description"]
        parameters.append(parameter)
    return sorted(parameters, key=lambda parameter: parameter["in"] != "path")  # Path first.


def _format_parameter(formats: Sequence[Format]) -> dict[str, Any]:
    """The OpenAPI parameter that chooses which of `formats` a route answers in."""
    named = listed([f"`{format.name}` (`{format.media_type}`)" for format in formats], "or")
    return {
        "name": FORMAT_PARAMETER,
        "in": "query",
        "required": False,
        "schema": {"type": "string", "enum": [format.name for format in formats]},
        "description": f"The format of the answer: {named}. Without it, the `Accept` header"
        f" chooses one by its media type, and without that, the answer is `{formats[0].name}`."
        " A format that isn't one of them, or whose package isn't installed, is not acceptable"
        " (406).",
    }


def _format_schema(format: Format) -> dict[str, Any]:
    """The JSON Schema of an answer in `format`, which is text or else bytes."""
    text = {"type": "string"} if format.media_type.startswith("text/") else {}
    return {**text, "description": format.description}


def _request_body(model: type[BaseModel], references: References) -> dict[str, Any]:
    """The OpenAPI request body of a route that reads a JSON body of `model`."""
    schema = references[(model, "validation")]
    return {"required": True, "content": {JSON_MEDIA_TYPE: {"schema": schema}}}
