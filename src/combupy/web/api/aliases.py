"""Aliases over HTTP: another system's code for an entity, resolved to the entity it meant as of an
instant.

The answer is the entity that the Python API's alias read gives (`combupy.query.by_alias`), as
the entity route answers it (`combupy.web.api.entities.Entity`). A code means one entity at a
time, across all datasets, and may pass from one entity to another over time.
"""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import Response

from combupy.query import by_alias
from combupy.web.api.entities import Entity
from combupy.web.parameters import AsOfParameters
from combupy.web.problems import ProblemError
from combupy.web.responses import json_response


class AliasParameters(AsOfParameters):
    """The parameters of an alias's resolution: its scheme and code, and the as-of instant."""

    scheme: str
    """The alias scheme: the other system whose codes it is, such as `cl.cut`."""
    code: str
    """The alias's code in its scheme, such as `16101`. It may hold a `/`, as the last part of
    the path."""


def resolve_alias(request: Request) -> Response:
    """The entity that an alias, another system's code for an entity, meant at the as-of
    instant, whatever its entity type, with the attributes in force then. A code means one entity
    at a time, and may pass from one entity to another over time. A code that meant no entity
    then, or a scheme that no alias has, is not found (404)."""
    parameters = AliasParameters.from_request(request)
    try:
        found = by_alias(parameters.scheme, parameters.code, parameters.as_of)
    except LookupError as error:
        raise ProblemError(404, str(error)) from None
    if found is None:
        raise ProblemError(
            404,
            f"{parameters.scheme} {parameters.code} meant no entity as of"
            f" {parameters.as_of.isoformat()}",
        )
    return json_response(Entity.of(found), time_zone=parameters.time_zone)
