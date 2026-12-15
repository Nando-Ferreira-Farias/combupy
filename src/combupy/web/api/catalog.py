"""The catalog over HTTP: its entity types and hierarchies, and the datasets in the registry.

These lists fit one page: their `next` is always null.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field
from starlette.requests import Request

from combupy.datasets import datasets
from combupy.registry import current
from combupy.web.responses import Page, ResponseModel


class EntityType(ResponseModel):
    """An entity type: a kind of entity. Types form a tree, and an entity of a subtype also
    counts as its parent type."""

    code: str
    """The entity type's code, such as `site`."""
    name: str
    """The entity type's name."""
    parent: str | None
    """The code of its parent type, or null for a type at the root of the tree."""
    abstract: bool
    """Whether it is an abstract type, which only groups subtypes: no entity has it as its own
    type."""


class EntityTypes(Page[EntityType]):
    """The catalog's entity types, each after its parent type."""


def list_entity_types(request: Request) -> EntityTypes:
    """The catalog's entity types, each after its parent type."""
    catalog = current().catalog
    return EntityTypes(
        results=[EntityType.model_validate(info) for info in catalog.entity_types.values()],
        next=None,
    )


class HierarchyRule(ResponseModel):
    """A (parent type, child type) pair a hierarchy allows. A rule with no parent type marks a
    root type."""

    parent: str | None
    """The code of the parent's entity type, or null for a root type."""
    child: str
    """The code of the child's entity type."""


class Hierarchy(ResponseModel):
    """A hierarchy: a named tree of entities that changes over time."""

    code: str
    """The hierarchy's code, such as `geo_admin`."""
    name: str
    """The hierarchy's name."""
    description: str
    """What the hierarchy holds."""
    rules: list[HierarchyRule]
    """The hierarchy rules: which entity types may sit under which. Rules match subtypes on
    both sides."""


class Hierarchies(Page[Hierarchy]):
    """The catalog's hierarchies."""


def list_hierarchies(request: Request) -> Hierarchies:
    """The catalog's hierarchies, with their hierarchy rules."""
    catalog = current().catalog
    return Hierarchies(
        results=[Hierarchy.model_validate(info) for info in catalog.hierarchies.values()],
        next=None,
    )


type DatasetKind = Annotated[
    Literal["curated", "source", "derived"],
    Field(
        description="What a dataset is: `curated` (a curated folder), `source` (a loader) or"
        " `derived` (a derivation)."
    ),
]
"""`combupy.facts.DatasetKind`, with its description for the OpenAPI document, which a type alias
has only from a `Field`."""


class Dataset(ResponseModel):
    """A dataset: a source of facts, such as a curated folder, a loader or a derivation. It keeps
    its own versions of every fact it states."""

    key: str
    """The dataset's key, such as `cl.curated`."""
    kind: DatasetKind
    """What the dataset is."""
    priority: int
    """The dataset's priority: when datasets disagree, readers see the dataset with the lowest
    priority number, and ties go to the dataset key that sorts first."""
    timezone: str | None
    """The time zone in which plain dates in its facts are local days, or null for TIME_ZONE's."""
    description: str
    """What the dataset holds."""


class Datasets(Page[Dataset]):
    """The datasets in the registry, in the order they win when they disagree."""


def list_datasets(request: Request) -> Datasets:
    """The datasets in the registry, in the order they win when they disagree: by priority (the
    lowest number first), then by key."""
    return Datasets(
        results=[Dataset.model_validate(dataset) for dataset in datasets()],
        next=None,
    )
