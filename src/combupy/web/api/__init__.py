"""combupy's built-in routes: the registry over HTTP, read-only.

A project's `urls.py` includes them under a prefix of its choice, `/api` in a new project::

    urlpatterns = [include("/api", api_routes())]

Each route is a thin view over combupy's public Python API, which holds every rule: a route never
answers what Python wouldn't. The views and their response models are in a module per area:
`catalog` (entity types, hierarchies, datasets), `entities`, `entity_facts` (an entity's claims
and attribute versions), `hierarchies` (ancestors, descendants and trees), `aliases`,
`relations` and, when the project's TIMESERIES setting is on, `tickers` (tickers, their
series, and one series' points) and `values` (querying a ticker), whose points answer in each
format of `combupy.web.encoders`. With
TIMESERIES off, the time-series routes aren't mounted, and the OpenAPI document leaves them out.

To add a route: if the Python API lacks the read it needs, add the read there first, then write
the view and its models in its area's module, and add the route to `api_routes`. Describe the
route in its view's docstring, and each model and field in its docstring, in GLOSSARY.md's terms:
they are the OpenAPI document's descriptions, which its check (`tests/test_api_openapi.py`)
requires of every route, parameter and schema.
"""

from __future__ import annotations

from starlette.routing import BaseRoute

from combupy.registry import current
from combupy.web import encoders
from combupy.web.api import (
    aliases,
    catalog,
    entities,
    entity_facts,
    hierarchies,
    relations,
    tickers,
    values,
)
from combupy.web.routing import route


def api_routes() -> list[BaseRoute]:
    """combupy's built-in routes, for a project's `urlpatterns`: the time-series routes only
    when the current project's TIMESERIES setting is on."""
    routes: list[BaseRoute] = [
        route("/entity-types", catalog.list_entity_types, response_model=catalog.EntityTypes),
        route("/hierarchies", catalog.list_hierarchies, response_model=catalog.Hierarchies),
        route("/datasets", catalog.list_datasets, response_model=catalog.Datasets),
        route(
            "/entity-types/{code}/entities",
            entities.list_entities,
            parameters=entities.EntityListParameters,
            response_model=entities.Entities,
        ),
        route(
            "/entities/{id}",
            entities.get_entity,
            parameters=entities.EntityParameters,
            response_model=entities.Entity,
        ),
        route(
            "/entities/{id}/claims",
            entity_facts.list_claims,
            parameters=entities.EntityParameters,
            response_model=entity_facts.Claims,
        ),
        route(
            "/entities/{id}/attribute-versions",
            entity_facts.list_attribute_versions,
            parameters=entities.EntityParameters,
            response_model=entity_facts.AttributeVersions,
        ),
        route(
            "/entities/{id}/ancestors",
            hierarchies.list_ancestors,
            parameters=hierarchies.AncestorParameters,
            response_model=hierarchies.Ancestors,
        ),
        route(
            "/entities/{id}/descendants",
            hierarchies.list_descendants,
            parameters=hierarchies.EntityInHierarchyParameters,
            response_model=hierarchies.Descendants,
        ),
        route(
            "/hierarchies/{code}/tree",
            hierarchies.get_tree,
            parameters=hierarchies.TreeParameters,
            response_model=hierarchies.Tree,
        ),
        route(
            "/aliases/{scheme}/{code:path}",
            aliases.resolve_alias,
            parameters=aliases.AliasParameters,
            response_model=entities.Entity,
        ),
        route(
            "/relations/{code}/versions",
            relations.list_relation_versions,
            parameters=relations.RelationVersionsParameters,
            response_model=relations.RelationVersions,
        ),
    ]
    if current().settings.TIMESERIES:
        routes += [
            route(
                "/tickers",
                tickers.list_tickers,
                parameters=tickers.TickerListParameters,
                response_model=tickers.Tickers,
            ),
            route(
                "/tickers/{code}",
                tickers.get_ticker,
                parameters=tickers.TickerParameters,
                response_model=tickers.Ticker,
            ),
            route(
                "/tickers/{code}/series",
                tickers.list_series,
                parameters=tickers.SeriesListParameters,
                response_model=tickers.SeriesPage,
            ),
            route(
                "/series/{id}/points",
                tickers.read_series_points,
                parameters=tickers.SeriesPointsParameters,
                response_model=encoders.Points,
                formats=encoders.FORMATS,
            ),
            route(
                "/tickers/{code}/values",
                values.query_values,
                methods=("POST",),
                parameters=values.ValuesParameters,
                request_model=values.QueryBody,
                response_model=encoders.Points,
                formats=encoders.FORMATS,
            ),
        ]
    return routes
