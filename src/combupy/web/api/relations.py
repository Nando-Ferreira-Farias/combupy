"""Relations over HTTP: a relation's versions in force as of an instant, each with its dataset.

The versions are those the Python API's relation read gives (`combupy.relations`). Relations have
no priority, so every dataset's version in force comes back, and callers choose between them.
They come in that read's order, by the keys of the entities they link, then in the order datasets
win. Having no numeric id, they are paged by that order's key
(`combupy.web.paging.KeysetPageParameters` and `combupy.relations.position`).
"""

from __future__ import annotations

from typing import Annotated

from starlette.requests import Request
from starlette.responses import Response

from combupy.models import Relation
from combupy.registry import current
from combupy.relations import position, relation
from combupy.web.api.catalog import Dataset
from combupy.web.paging import KeysetPageParameters, not_a_cursor
from combupy.web.parameters import AsOfParameters, NumericId, malformed_parameter
from combupy.web.problems import ProblemError
from combupy.web.responses import JsonValue, Page, Period, ResponseModel, json_response


class RelationVersion(ResponseModel):
    """A dataset's version of a relation in force at the as-of instant: a typed, time-bound link
    between several entities, as that dataset states it."""

    dataset: Dataset
    """The dataset that states the version."""
    period: Period
    """The version's validity period."""
    entities: dict[str, str]
    """The keys of the entities the version links, by entity column, such as
    `{"machine": "cl.machine.m1", "site": "cl.site.s"}`."""
    columns: dict[str, JsonValue]
    """The values of the relation's other columns, by name."""

    @classmethod
    def of(cls, version: Relation) -> RelationVersion:
        """The version, as the Python API read it."""
        code = type(version)._meta.code
        assert code is not None
        info = current().catalog.relations[code]
        return cls(
            dataset=Dataset.model_validate(version.dataset),
            period=Period.model_validate(version.period),
            entities={name: getattr(version, name) for name in info.entities},
            columns={name: getattr(version, name) for name in info.columns},
        )


class RelationVersions(Page[RelationVersion]):
    """A page of a relation's versions in force at the as-of instant, every dataset's, ordered by
    the keys of the entities they link, then in the order datasets win."""


class RelationVersionsParameters(AsOfParameters, KeysetPageParameters):
    """The parameters of the list of a relation's versions."""

    code: str
    """The relation's code, such as `supply`."""
    entity: Annotated[int | None, NumericId("entity")] = None
    """Only the versions that name this entity, by its numeric id, in any of their entity
    columns."""


def list_relation_versions(request: Request) -> Response:
    """The versions of a relation in force at the as-of instant: every dataset's, each with its
    dataset, as relations have no priority and callers choose between datasets. They come ordered
    by the keys of the entities they link, then in the order datasets win (the lowest priority
    number first). `entity` keeps the versions that name an entity. An unknown relation is not
    found (404)."""
    parameters = RelationVersionsParameters.from_request(request)
    try:
        read = relation(parameters.code).as_of(parameters.as_of)
    except LookupError as error:
        raise ProblemError(404, str(error)) from None
    if parameters.entity is not None:
        read = read.naming(parameters.entity)
    if parameters.after is not None:
        try:
            read = read.after(parameters.after)
        except ValueError:  # The cursor of another list.
            cursor = request.query_params["cursor"]
            raise malformed_parameter("cursor", str(not_a_cursor(cursor))) from None
    found, next = parameters.paged(request, read[: parameters.limit + 1], position)
    page = RelationVersions(results=[RelationVersion.of(version) for version in found], next=next)
    return json_response(page, time_zone=parameters.time_zone)
