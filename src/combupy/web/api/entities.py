"""Entities over HTTP: the entities of an entity type as of an instant, and one entity by id.

An entity answers as the Python API reads it (`combupy.query`): with its id, key, entity type,
resolved name, lifetime, and the attributes in force at the as-of instant from the dataset with
the lowest priority number. The list of a type's entities, its subtypes' included, is paged in id
order (`combupy.web.paging`).
"""

from __future__ import annotations

from typing import Annotated, Any, Self

from starlette.requests import Request
from starlette.responses import Response

from combupy.models import EntityType
from combupy.query import entities, entity
from combupy.registry import current
from combupy.web.paging import PageParameters
from combupy.web.parameters import AsOfParameters, NumericId
from combupy.web.problems import not_found_if_missing
from combupy.web.responses import JsonValue, Page, Period, ResponseModel, json_response


class EntitySummary(ResponseModel):
    """An entity in short: its id, key, entity type and name, without its lifetime and
    attributes, which the read of one entity by its id gives."""

    id: int
    """The entity's numeric id, which never changes."""
    key: str
    """The entity's key: its permanent, human-readable identifier, unique in the registry, such
    as `cl.site.s`."""
    type: str
    """The code of the entity's own entity type, such as `solar_park`."""
    name: str
    """The entity's name, as the claim of the dataset with the lowest priority number gives it."""

    @classmethod
    def of_entity(cls, entity: EntityType, **fields: Any) -> Self:
        """The model of `entity`, as the Python API read it, with the `fields` that a model
        extending the summary adds."""
        return cls(
            id=entity.id, key=entity.key, type=_type_code(entity), name=entity.name, **fields
        )


class Entity(EntitySummary):
    """An entity: a real-world thing tracked over time, as it stands at the as-of instant."""

    lifetime: Period
    """The entity's lifetime: the period during which it exists."""
    attributes: dict[str, JsonValue]
    """The entity's attributes, those of its entity type and of the types above it, by name: the
    whole version in force at the as-of instant of the dataset with the lowest priority number,
    type by type, or null when none is in force."""

    @classmethod
    def of(cls, entity: EntityType) -> Entity:
        """The entity, as the Python API read it."""
        names = current().catalog.attributes(_type_code(entity))
        return cls.of_entity(
            entity,
            lifetime=Period.model_validate(entity.lifetime),
            attributes={name: getattr(entity, name) for name in names},
        )


def _type_code(entity: EntityType) -> str:
    """The code of `entity`'s own entity type."""
    code = type(entity)._meta.code
    assert code is not None
    return code


EntityId = Annotated[int, NumericId("entity")]
"""An entity's numeric id, as a path parameter. (Not a `type` alias: Pydantic would make it a
component of its own, which a parameter can't refer to.)"""


class EntityParameters(AsOfParameters):
    """The parameters of a read of one entity, by its id, as of an instant."""

    id: EntityId
    """The entity's numeric id, which never changes."""


def get_entity(request: Request) -> Response:
    """One entity, whatever its entity type, as it stands at the as-of instant, with the
    attributes in force then. An unknown id, or an entity that doesn't exist at the as-of
    instant, is not found (404)."""
    parameters = EntityParameters.from_request(request)
    with not_found_if_missing():
        found = entity(parameters.id, parameters.as_of)
    return json_response(Entity.of(found), time_zone=parameters.time_zone)


class Entities(Page[Entity]):
    """A page of the entities of an entity type that exist at the as-of instant, in id order."""


class EntityListParameters(AsOfParameters, PageParameters):
    """The parameters of the list of an entity type's entities."""

    code: str
    """The code of the entity type, such as `site`. Its subtypes' entities are listed too."""
    key: str | None = None
    """Only the entity with this key, such as `cl.site.s`: the way to find an entity's id."""


def list_entities(request: Request) -> Response:
    """The entities of an entity type, its subtypes' included, that exist at the as-of instant,
    each with the attributes in force then, in id order. An unknown entity type is not found
    (404)."""
    parameters = EntityListParameters.from_request(request)
    with not_found_if_missing():
        read = entities(parameters.code).as_of(parameters.as_of).order_by("id")
    if parameters.key is not None:
        read = read.filter(key=parameters.key)
    if parameters.after is not None:
        read = read.filter(id__gt=parameters.after)
    found, next = parameters.paged(request, read[: parameters.limit + 1], lambda e: e.id)
    page = Entities(results=[Entity.of(entity) for entity in found], next=next)
    return json_response(page, time_zone=parameters.time_zone)
