"""Building the web application from a project's settings.

The application serves the routes of the project's ROOT_URLCONF module, and its OpenAPI document
at `/openapi.json`. It is built once per server process, and sets up the registry and its engine
then, not on the first request: requests run in threads, and the registry's lazy set-up isn't
safe across them. It has no lifespan, which a2wsgi would never run.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from combupy.conf import Settings
from combupy.registry import setup
from combupy.web.openapi import openapi_document
from combupy.web.problems import EXCEPTION_HANDLERS
from combupy.web.responses import json_response

OPENAPI_PATH = "/openapi.json"


def build_application(settings: Settings | None = None) -> Starlette:
    """The web application of the project of `settings` (default: the current project's)."""
    registry = setup(settings)
    registry.engine  # noqa: B018 (Made now, see the module's docstring.)
    routes = list(registry.settings.import_urlconf().urlpatterns)
    document = openapi_document(routes)
    return Starlette(
        routes=[*routes, Route(OPENAPI_PATH, _serving(document), include_in_schema=False)],
        exception_handlers=EXCEPTION_HANDLERS,
    )


def _serving(document: dict[str, Any]) -> Callable[[Request], Awaitable[Response]]:
    """A view that answers the OpenAPI document."""

    async def openapi(request: Request) -> Response:
        """The OpenAPI document of the application's routes."""
        return json_response(document, time_zone="UTC")  # The document holds no instants.

    return openapi
