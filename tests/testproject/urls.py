"""The test project's routes: combupy's built-in routes under `/api/`, and two of the project's
own, which read the registry through the Python API.

- `GET /capacity?site=...&as_of=...`: a sync view, which runs in the threadpool.
- `POST /capacities`: an async view, which reads its JSON body and runs its database work in the
  threadpool.
"""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request

from combupy.web.api import api_routes
from combupy.web.responses import ResponseModel
from combupy.web.routing import include, route
from tests.testproject.models import Site


class Capacity(ResponseModel):
    """A site's capacity at an as-of instant."""

    key: str
    """The site's key."""
    capacity_mw: Decimal | None
    """Its capacity in MW, or null when no dataset states one then."""


def site_capacity(request: Request) -> Capacity:
    """The capacity of the site whose key is `site`, at the as-of instant `as_of`."""
    site = Site.objects.as_of(request.query_params["as_of"]).get(key=request.query_params["site"])
    return Capacity(key=site.key, capacity_mw=site.capacity_mw)


class Sites(BaseModel):
    """Which sites, at which as-of instant."""

    model_config = ConfigDict(use_attribute_docstrings=True)

    sites: list[str]
    """The sites' keys."""
    as_of: str
    """The as-of instant: an ISO 8601 timestamp, or a date for local midnight in TIME_ZONE."""


class Capacities(ResponseModel):
    """Sites' capacities at an as-of instant."""

    results: list[Capacity]
    """Each site's capacity, by key."""


async def capacities(request: Request) -> Capacities:
    """The capacities of the sites a request names, at the as-of instant it gives."""
    asked = Sites.model_validate_json(await request.body())

    def read() -> list[Site]:
        return list(Site.objects.as_of(asked.as_of).filter(key__in=asked.sites))

    sites = await run_in_threadpool(read)
    return Capacities(
        results=[Capacity(key=site.key, capacity_mw=site.capacity_mw) for site in sites]
    )


urlpatterns = [
    include("/api", api_routes()),
    route("/capacity", site_capacity),
    route(
        "/capacities",
        capacities,
        methods=("POST",),
        request_model=Sites,
        response_model=Capacities,
    ),
]
