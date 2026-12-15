"""combupy's HTTP API: the web application that serves a project (`combupy[api]`).

A project's `asgi.py` and `wsgi.py`, which `startproject` writes, build it from the project's
settings::

    from combupy.web import get_asgi_application

    application = get_asgi_application()

The application sets up the registry, then serves the routes of the `urlpatterns` list in the
ROOT_URLCONF module, which a project writes with the helpers of `combupy.web.routing` and which
includes combupy's built-in routes (`combupy.web.api`) under a prefix of its choice. It answers
every error as a problem details object (`combupy.web.problems`), and describes every route in an
OpenAPI document at `/openapi.json` (`combupy.web.openapi`). The ASGI application and the WSGI
one, which runs it through a2wsgi, give the same answers.

The modules: `application` (building the application), `routing` (declaring routes), `api` (the
built-in routes), `responses` (what routes answer: JSON bodies and pages), `problems` (errors)
and `openapi` (the OpenAPI document).

This module imports none of `combupy[api]`'s packages itself, so that building the application
without them says what to install.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, cast

from combupy.conf import Settings, SettingsError
from combupy.text import listed

if TYPE_CHECKING:
    from _typeshed.wsgi import WSGIApplication
    from a2wsgi.asgi_typing import ASGIApp
    from starlette.applications import Starlette

API_PACKAGES = {"starlette": "Starlette", "a2wsgi": "a2wsgi", "pydantic": "Pydantic"}
"""The packages of `combupy[api]` that the application needs, by module, with their names. The
servers (uvicorn, or a WSGI server) are the caller's."""


def get_asgi_application(settings: Settings | None = None) -> Starlette:
    """The web application of the project of `settings` (default: the current project's), for
    uvicorn or any ASGI server.

    Raises `combupy.conf.SettingsError` without `combupy[api]`, and for broken settings.
    """
    _check_api_installed()
    from combupy.web.application import build_application

    return build_application(settings)


def get_wsgi_application(settings: Settings | None = None) -> WSGIApplication:
    """The web application of the project of `settings` (default: the current project's), for
    gunicorn or any WSGI server: the ASGI application, run through a2wsgi.

    Raises `combupy.conf.SettingsError` without `combupy[api]`, and for broken settings.
    """
    _check_api_installed()
    from a2wsgi import ASGIMiddleware

    from combupy.web.application import build_application

    application = ASGIMiddleware(cast("ASGIApp", build_application(settings)))
    return cast("WSGIApplication", application)  # a2wsgi types the environ more strictly.


def _check_api_installed() -> None:
    """Raise SettingsError unless `combupy[api]`'s packages are installed."""
    missing = [name for module, name in API_PACKAGES.items() if not _importable(module)]
    if missing:
        which = "which is" if len(missing) == 1 else "which are"
        raise SettingsError(
            f"the web application needs {listed(missing)}, {which} missing: install combupy[api]"
        )


def _importable(module: str) -> bool:
    try:
        importlib.import_module(module)
    except ImportError:
        return False
    return True
