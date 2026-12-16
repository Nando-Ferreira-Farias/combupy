"""Building the web application from a project's settings.

The application serves the routes of the project's ROOT_URLCONF module, and its OpenAPI document
at `/openapi.json`. Web pages on the origins of CORS_ALLOWED_ORIGINS may call it from a browser,
and read the headers that the document says its routes answer, such as the `columns` map of
points in CSV. The DEBUG setting decides whether its answer to an unexpected error shows the
traceback (see `combupy.web.problems`). Starlette's own debug mode stays off: it would answer
such an error with a page of its own, not a problem.

The application is built once per server process, and sets up the registry and its engine then,
not on the first request: requests run in threads, and the registry's lazy set-up isn't safe
across them. It has no lifespan, which a2wsgi would never run.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from http import HTTPStatus
from typing import Any

from starlette.applications import Starlette
from starlette.datastructures import Headers
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from combupy.conf import Settings
from combupy.registry import setup
from combupy.web.openapi import openapi_document
from combupy.web.problems import EXCEPTION_HANDLERS, InternalErrors
from combupy.web.responses import json_response

OPENAPI_PATH = "/openapi.json"
CORS_METHODS = ("GET", "POST")
"""The methods a web page on an allowed origin may use: the API's."""


def build_application(settings: Settings | None = None) -> Starlette:
    """The web application of the project of `settings` (default: the current project's)."""
    registry = setup(settings)
    registry.engine  # noqa: B018 (Made now, see the module's docstring.)
    routes = list(registry.settings.import_urlconf().urlpatterns)
    document = openapi_document(routes)
    origins = registry.settings.CORS_ALLOWED_ORIGINS
    return Starlette(
        routes=[*routes, Route(OPENAPI_PATH, _serving(document), include_in_schema=False)],
        middleware=[
            # The first is the outermost, so that the answer to an error has CORS headers too.
            Middleware(
                CORS,
                allow_origins=origins,
                allow_methods=CORS_METHODS,
                expose_headers=_answered_headers(document),
            ),
            Middleware(InternalErrors, debug=registry.settings.DEBUG),
        ],
        exception_handlers=EXCEPTION_HANDLERS,
        debug=False,  # See the module's docstring.
    )


class CORS(CORSMiddleware):
    """Starlette's CORS middleware, except that a preflight request it refuses goes on to the
    application, as without CORS: its answer has no CORS headers, and is a problem like any
    other error. Starlette's own would be a `text/plain` 400 with some CORS headers."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] == "OPTIONS":
            headers = Headers(scope=scope)
            preflight = "origin" in headers and "access-control-request-method" in headers
            if preflight and self.preflight_response(headers).status_code != HTTPStatus.OK:
                await self.app(scope, receive, send)
                return
        await super().__call__(scope, receive, send)


def _answered_headers(document: dict[str, Any]) -> list[str]:
    """The headers that the routes of the OpenAPI `document` answer, such as the one that holds
    the `columns` map of points in CSV."""
    return sorted(
        {
            name
            for item in document["paths"].values()
            for operation in item.values()
            for answer in operation["responses"].values()
            for name in answer.get("headers", {})
        }
    )


def _serving(document: dict[str, Any]) -> Callable[[Request], Awaitable[Response]]:
    """A view that answers the OpenAPI document."""

    async def openapi(request: Request) -> Response:
        """The OpenAPI document of the application's routes."""
        return json_response(document, time_zone="UTC")  # The document holds no instants.

    return openapi
