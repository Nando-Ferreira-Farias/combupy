"""Where an entity's values come from, over HTTP: its claims and every dataset's attribute
versions, each marked with whether readers see it at the as-of instant.

The routes answer the read model behind `combupy show` (`combupy.entity_facts`), and their
results are the objects of `combupy show --json`'s `claims` and `attributes` lists. The entity is
read whether it exists at the as-of instant or not: when it doesn't, readers see none of its
facts. The lists fit one page: their `next` is always null.
"""

from __future__ import annotations

from typing import Any, Self

from starlette.requests import Request
from starlette.responses import Response

from combupy import facts
from combupy.entity_facts import DatasetVersion, EntityFacts, entity_facts
from combupy.web.api.entities import EntityParameters
from combupy.web.problems import not_found_if_missing
from combupy.web.responses import JsonValue, Page, Period, ResponseModel, json_response


def _read(parameters: EntityParameters) -> EntityFacts:
    """The facts of the entity `parameters` names, at their as-of instant. An unknown id is not
    found (404)."""
    with not_found_if_missing():
        return entity_facts(parameters.id, parameters.as_of)


class EntityFact(ResponseModel):
    """A fact about an entity, as one dataset states it, marked with whether readers see it at
    the as-of instant."""

    dataset: str
    """The key of the dataset that states it, such as `cl.curated`."""
    priority: int
    """The dataset's priority: when datasets disagree, readers see the dataset with the lowest
    priority number, and ties go to the dataset key that sorts first."""
    seen: bool
    """Whether readers see it at the as-of instant. They see the claim of the dataset that ranks
    first, whatever the instant, unless the entity doesn't exist then; and an attribute version
    when the entity exists then, the version is in force then, and its dataset ranks first among
    the datasets with a version of the same entity type's attributes in force then."""
    key: str
    """The entity's key, such as `cl.site.s`."""
    type: str
    """The code of an entity type, such as `site`: the one the dataset gives the entity, for a
    claim; the one that declares the attributes, the entity's own type or a type above it, for
    an attribute version. An entity has versions for each type of its lineage that declares
    attributes."""
    valid: Period
    """Its validity period: for a claim, the lifetime the dataset gives the entity."""

    @classmethod
    def of_stated(cls, stated: DatasetVersion[Any], **fields: Any) -> Self:
        """The model of the fact `stated`, as the Python API read it, with the `fields` that its
        kind of fact adds."""
        return cls(
            dataset=stated.dataset.key,
            priority=stated.dataset.priority,
            seen=stated.seen,
            key=stated.version.key,
            type=stated.version.type_code,
            valid=Period.model_validate(stated.version.period),
            **fields,
        )


class Claim(EntityFact):
    """A dataset's claim of the entity: its statement that the entity exists, with the name and
    lifetime that dataset gives it, and whether readers see it at the as-of instant."""

    name: str
    """The name the dataset gives the entity."""

    @classmethod
    def of(cls, stated: DatasetVersion[facts.Claim]) -> Claim:
        """The claim, as the Python API read it."""
        return cls.of_stated(stated, name=stated.version.name)


class Claims(Page[Claim]):
    """Every dataset's claim of an entity, the claim of the dataset that ranks first first."""


def list_claims(request: Request) -> Response:
    """Every dataset's claim of an entity, whatever its lifetime, the claim of the dataset that
    ranks first first, each marked with whether readers see it at the as-of instant. An unknown
    id is not found (404)."""
    parameters = EntityParameters.from_request(request)
    found = _read(parameters)
    page = Claims(results=[Claim.of(stated) for stated in found.claims], next=None)
    return json_response(page, time_zone=parameters.time_zone)


class AttributeVersion(EntityFact):
    """A dataset's version of the entity's attributes of one entity type: their values over one
    validity period, and whether readers see it at the as-of instant."""

    attributes: dict[str, JsonValue]
    """The values the version gives the attributes the entity type declares, by name. An
    attribute the version gives no value is left out."""

    @classmethod
    def of(cls, stated: DatasetVersion[facts.AttributeVersion]) -> AttributeVersion:
        """The version, as the Python API read it."""
        return cls.of_stated(stated, attributes=dict(stated.version.attributes))


class AttributeVersions(Page[AttributeVersion]):
    """Every dataset's versions of an entity's attributes: entity type by entity type of its
    lineage (the root type first), then by start (an open start first), then in the order
    datasets win."""


def list_attribute_versions(request: Request) -> Response:
    """Every dataset's versions of an entity's attributes, whatever its lifetime, each marked
    with whether readers see it at the as-of instant: entity type by entity type of its lineage
    (the root type first), then by start (an open start first), then in the order datasets win.
    An unknown id is not found (404)."""
    parameters = EntityParameters.from_request(request)
    found = _read(parameters)
    page = AttributeVersions(
        results=[AttributeVersion.of(stated) for stated in found.attributes], next=None
    )
    return json_response(page, time_zone=parameters.time_zone)
