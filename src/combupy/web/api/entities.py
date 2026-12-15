"""Entities over HTTP: the entities of an entity type as of an instant, and one entity by id.

An entity answers as the Python API reads it (`combupy.query`): with its id, key, entity type,
resolved name, lifetime, and the attributes in force at the as-of instant from the dataset with
the lowest priority number. The list of a type's entities, its subtypes' included, is paged in id
order (`combupy.web.paging`).
"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import WithJsonSchema
from starlette.requests import Request
from starlette.responses import Response

from combupy.models import EntityType
from combupy.query import entities, entity
from combupy.registry import current
from combupy.web.paging import PageParameters
from combupy.web.parameters import AsOfParameters, read_with
from combupy.web.problems import ProblemError
from combupy.web.responses import Page, Period, ResponseModel, json_response

type AttributeValue = Annotated[
    Any,
    WithJsonSchema(
        {
            "type": ["string", "number", "boolean", "null"],
            "description": "An attribute's value: see the attributes of an entity.",
        }
    ),
]
"""An attribute's value, as JSON writes it (see `Entity.attributes`)."""


class Entity(ResponseModel):
    """An entity: a real-world thing tracked over time, as it stands at the as-of instant."""

    id: int
    """The entity's numeric id, which never changes."""
    key: str
    """The entity's key: its permanent, human-readable identifier, unique in the registry, such
    as `cl.site.s`."""
    type: str
    """The code of the entity's own entity type, such as `solar_park`."""
    name: str
    """The name the claim of the dataset with the lowest priority number gives it."""
    lifetime: Period
    """The entity's lifetime: the period during which it exists."""
    attributes: dict[str, AttributeValue]
    """The entity's attributes, those of its entity type and of the types above it, by name: the
    whole version in force at the as-of instant of the dataset with the lowest priority number,
    type by type, or null when none is in force. Numeric values are strings, to keep every digit;
    dates are ISO dates and timestamps ISO 8601 timestamps with the offset of the response's
    time zone; a code is its code and a reference the key of the entity it names. A float's NaN
    and infinities are the strings `NaN`, `Infinity` and `-Infinity`."""

    @classmethod
    def of(cls, entity: EntityType) -> Entity:
        """The entity, as the Python API read it."""
        code = type(entity)._meta.code
        assert code is not None
        return cls(
            id=entity.id,
            key=entity.key,
            type=code,
            name=entity.name,
            lifetime=Period.model_validate(entity.lifetime),
            attributes={name: getattr(entity, name) for name in current().catalog.attributes(code)},
        )


def entity_id(text: str) -> int:
    """The entity id `text` writes. Raises ValueError when it writes none."""
    if not text.isascii() or not text.isdigit():
        raise ValueError(f"{text!r} is not an entity id, which is a whole number")
    return int(text)


EntityId = Annotated[int, read_with(entity_id), WithJsonSchema({"type": "integer"})]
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
    try:
        found = entity(parameters.id, parameters.as_of)
    except LookupError as error:
        raise ProblemError(404, str(error)) from None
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
    try:
        read = entities(parameters.code).as_of(parameters.as_of).order_by("id")
    except LookupError as error:
        raise ProblemError(404, str(error)) from None
    if parameters.key is not None:
        read = read.filter(key=parameters.key)
    if parameters.after is not None:
        read = read.filter(id__gt=parameters.after)
    found, next = parameters.paged(request, read[: parameters.limit + 1], lambda e: e.id)
    page = Entities(results=[Entity.of(entity) for entity in found], next=next)
    return json_response(page, time_zone=parameters.time_zone)
