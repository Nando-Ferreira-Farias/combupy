"""Declaring routes: the helpers of a project's `urls.py`, which combupy's built-in routes use too.

A project's ROOT_URLCONF module lists its routes in `urlpatterns`::

    from combupy.web.api import api_routes
    from combupy.web.routing import include, route

    urlpatterns = [
        include("/api", api_routes()),
        route("/status", status, response_model=Status),
    ]

`route` declares a route: its path, its view, the model of its path and query parameters
(`combupy.web.parameters`), and the Pydantic models of the JSON body it reads and of what it
answers, which the OpenAPI document describes, with the view's docstring as the route's
description. A view takes the Starlette request and returns its answer: a model of the declared
response model, which is answered as JSON with instants in TIME_ZONE (see
`combupy.web.responses`), or any Starlette response. A view may be sync or async; a sync view runs
in the threadpool, so that database work never blocks the server. `include` puts routes under a
prefix.

A route's models describe it, and the route checks neither the request nor the answer against
them. A view with a request model reads its body itself, so it is async (a sync view can't read
the body), and it runs its database work in the threadpool::

    async def capacities(request: Request) -> Capacities:
        asked = Sites.model_validate_json(await request.body())
        return await run_in_threadpool(read_capacities, asked)

    route("/capacities", capacities, methods=("POST",), request_model=Sites,
          response_model=Capacities)

A model's docstring and its fields' are their descriptions in the OpenAPI document (see
`combupy.web.responses.ResponseModel`; a request model sets `use_attribute_docstrings` itself).
A view with a parameters model reads them with `Model.from_request(request)`, which answers 400
when any is malformed.

A route that answers in more formats than JSON, as the built-in routes of points do in CSV, Arrow
and Parquet, declares them with `formats` (see `combupy.web.formats`), and its view answers in
the one `chosen_format` chooses for the request. A route with a response model and no formats
answers JSON alone: a request that asks for another format, by the `format` parameter or the
`Accept` header, is not acceptable (406).

Starlette's own `Route` and `Mount` work in `urlpatterns` too; the OpenAPI document lists such a
route without models.

To declare more about a route, give `ApiRoute` an attribute for it, `route` a parameter that sets
it, and `combupy.web.openapi` a part that describes it.
"""

from __future__ import annotations

import functools
import inspect
from collections.abc import Awaitable, Callable, Collection, Sequence
from typing import cast

from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import BaseRoute, Mount, Route

from combupy.registry import current
from combupy.web.formats import JSON_ONLY, Format, chosen_format
from combupy.web.parameters import Parameters
from combupy.web.responses import json_response

type Answer = Response | BaseModel
"""What a view returns: a Starlette response, or a model to answer as JSON."""
type View = Callable[[Request], Answer] | Callable[[Request], Awaitable[Answer]]
"""A view: a function, sync or async, from a request to its answer."""


class ApiRoute(Route):
    """A route, with what the OpenAPI document says about it."""

    def __init__(
        self,
        path: str,
        view: View,
        *,
        methods: Collection[str],
        name: str | None,
        request_model: type[BaseModel] | None,
        response_model: type[BaseModel] | None,
        parameters: type[Parameters] | None = None,
        formats: Sequence[Format] = (),
    ) -> None:
        json_only = response_model is not None and not formats
        super().__init__(path, _answering(view, json_only), methods=methods, name=name)
        self.parameters = parameters
        """The model of the path and query parameters the route takes, or None when it takes
        none."""
        self.request_model = request_model
        """The model of the JSON body the route reads, or None when it doesn't declare one."""
        self.response_model = response_model
        """The model of what the route answers, or None when the route doesn't declare one."""
        self.formats = tuple(formats)
        """The formats the route answers in, the first its default, or none when it answers only
        JSON. A format of JSON's media type is the response model's."""


def route(
    path: str,
    view: View,
    *,
    methods: Collection[str] = ("GET",),
    name: str | None = None,
    request_model: type[BaseModel] | None = None,
    response_model: type[BaseModel] | None = None,
    parameters: type[Parameters] | None = None,
    formats: Sequence[Format] = (),
) -> ApiRoute:
    """A route that answers requests for `path` with `view`.

    `path` is a Starlette path, such as `/sites/{code}`. `methods` are the HTTP methods the route
    answers (a `GET` route answers `HEAD` too), and any other method gets 405. `name` names the
    route for `request.url_for` (default: the view's name). `request_model` is the model of the
    JSON body the view reads, and `response_model` the model of what it answers, for the OpenAPI
    document: the route checks neither the body nor the answer against them, so a view that
    reads a body is async, and checks it itself. `parameters` is the model of the path and query
    parameters the route takes, which the view reads with `parameters.from_request(request)`.
    `formats` are the formats it answers in, when it answers in more than JSON, which the view
    chooses among with `combupy.web.formats.chosen_format` (the `format` parameter isn't in
    `parameters`).
    """
    return ApiRoute(
        path,
        view,
        methods=methods,
        name=name,
        request_model=request_model,
        response_model=response_model,
        parameters=parameters,
        formats=formats,
    )


def include(prefix: str, routes: Sequence[BaseRoute]) -> Mount:
    """`routes` under the path `prefix`, such as `/api`: a route for `/datasets` then answers
    `/api/datasets`."""
    return Mount("/" + prefix.strip("/"), routes=list(routes))


def _answering(view: View, json_only: bool) -> Callable[[Request], Awaitable[Response]]:
    """`view` as Starlette calls an endpoint: async, answering a response. A route that answers
    `json_only` refuses another format (406) once the view has answered, so that the request's
    other problems come first."""

    @functools.wraps(view)
    async def answer(request: Request) -> Response:
        result: Answer
        if inspect.iscoroutinefunction(view):
            result = await view(request)
        else:
            result = await run_in_threadpool(cast(Callable[[Request], Answer], view), request)
        if json_only:
            chosen_format(JSON_ONLY, request)
        if isinstance(result, Response):
            return result
        return json_response(result, time_zone=current().settings.TIME_ZONE)

    return answer
