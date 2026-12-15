"""Where an entity's values come from, over HTTP: its claims and every dataset's attribute
versions, each marked with whether readers see it at the as-of instant.

The routes answer the read model behind `combupy show` (`combupy.entity_facts`), and their
results are the objects of `combupy show --json`'s `claims` and `attributes` lists. The entity is
read whether it exists at the as-of instant or not: when it doesn't, readers see none of its
facts. The lists fit one page: their `next` is always null.
"""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import Response

from combupy import facts
from combupy.entity_facts import DatasetVersion, EntityFacts, entity_facts
from combupy.web.api.entities import EntityParameters
from combupy.web.problems import ProblemError
from combupy.web.responses import Page, Period, ResponseModel, json_response


def _read(parameters: EntityParameters) -> EntityFacts:
    """The facts of the entity `parameters` names, at their as-of instant. An unknown id is not
    found (404)."""
    try:
        return entity_facts(parameters.id, parameters.as_of)
    except LookupError as error:
        raise ProblemError(404, str(error)) from None


class Claim(ResponseModel):
    """A dataset's claim of the entity: its statement that the entity exists, with the name and
    lifetime that dataset gives it, and whether readers see it at the as-of instant."""

    dataset: str
    """The key of the dataset that states the claim, such as `cl.curated`."""
    priority: int
    """The dataset's priority: when datasets disagree, readers see the dataset with the lowest
    priority number, and ties go to the dataset key that sorts first."""
    seen: bool
    """Whether readers see this claim at the as-of instant: the claim of the dataset that ranks
    first names the entity, whatever the instant, unless the entity doesn't exist then."""
    key: str
    """The entity's key, such as `cl.site.s`."""
    type: str
    """The code of the entity type the dataset gives the entity, such as `site`."""
    name: str
    """The name the dataset gives the entity."""
    valid: Period
    """The claim's validity period: the lifetime the dataset gives the entity."""

    @classmethod
    def of(cls, stated: DatasetVersion[facts.Claim]) -> Claim:
        """The claim, as the Python API read it."""
        claim = stated.version
        return cls(
            dataset=stated.dataset.key,
            priority=stated.dataset.priority,
            seen=stated.seen,
            key=claim.key,
            type=claim.type_code,
            name=claim.name,
            valid=Period.model_validate(claim.period),
        )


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
