"""Declaring routes: the helpers of a project's `urls.py`, which combupy's built-in routes use too.

A project's ROOT_URLCONF module lists its routes in `urlpatterns`::

    from combupy.web.api import api_routes
    from combupy.web.routing import include, route

    urlpatterns = [
        include("/api", api_routes()),
        route("/status", status, response_model=Status),
    ]

`route` declares a route: its path, its view, the model of its parameters
(`combupy.web.parameters`) and the Pydantic model of what it answers, which the OpenAPI document
describes, with the view's docstring as the route's description. A view takes
the Starlette request and returns its answer: a model of the declared response model, which is
answered as JSON with instants in TIME_ZONE (see `combupy.web.responses`), or any Starlette
response. A view may be sync or async; a sync view runs in the threadpool, so that database work
never blocks the server. `include` puts routes under a prefix.

Starlette's own `Route` and `Mount` work in `urlpatterns` too; the OpenAPI document lists such a
route without a response model.

To declare more about a route (its request body, say), give `ApiRoute` an attribute
for it, `route` a parameter that sets it, and `combupy.web.openapi` a part that describes it.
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
        response_model: type[BaseModel] | None,
        parameters: type[Parameters] | None = None,
    ) -> None:
        super().__init__(path, _answering(view), methods=methods, name=name)
        self.parameters = parameters
        """The model of the path and query parameters the route takes, or None when it takes
        none."""
        self.response_model = response_model
        """The model of what the route answers, or None when the route doesn't declare one."""


def route(
    path: str,
    view: View,
    *,
    methods: Collection[str] = ("GET",),
    name: str | None = None,
    response_model: type[BaseModel] | None = None,
    parameters: type[Parameters] | None = None,
) -> ApiRoute:
    """A route that answers requests for `path` with `view`.

    `path` is a Starlette path, such as `/sites/{code}`. `methods` are the HTTP methods the route
    answers (a `GET` route answers `HEAD` too), and any other method gets 405. `name` names the
    route for `request.url_for` (default: the view's name). `response_model` is the model of what
    the view answers, for the OpenAPI document. `parameters` is the model of the path and query
    parameters the route takes, which the view reads with `parameters.from_request(request)`.
    """
    return ApiRoute(
        path, view, methods=methods, name=name, response_model=response_model, parameters=parameters
    )


def include(prefix: str, routes: Sequence[BaseRoute]) -> Mount:
    """`routes` under the path `prefix`, such as `/api`: a route for `/datasets` then answers
    `/api/datasets`."""
    return Mount("/" + prefix.strip("/"), routes=list(routes))


def _answering(view: View) -> Callable[[Request], Awaitable[Response]]:
    """`view` as Starlette calls an endpoint: async, answering a response."""

    @functools.wraps(view)
    async def answer(request: Request) -> Response:
        result: Answer
        if inspect.iscoroutinefunction(view):
            result = await view(request)
        else:
            result = await run_in_threadpool(cast(Callable[[Request], Answer], view), request)
        if isinstance(result, Response):
            return result
        return json_response(result, time_zone=current().settings.TIME_ZONE)

    return answer
