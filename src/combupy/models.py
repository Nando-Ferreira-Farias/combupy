"""The classes a project declares its catalog with, like Django models.

An entity type is a subclass of `EntityType` with an inner `Meta` class::

    from combupy import models

    class AdminArea(models.EntityType):
        class Meta:
            code = "admin_area"
            name = "Administrative area"
            abstract = True

    class Region(AdminArea):
        class Meta:
            code = "region"
            name = "Region"

Subclassing an entity type makes it the parent type: a region counts as an administrative area
everywhere. combupy reads the declarations when the models load (see `combupy.catalog`) and checks
them there, so a mistake in one class is reported together with the others.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Any

_creation_order = itertools.count()


@dataclass(frozen=True)
class EntityTypeOptions:
    """An entity type's declaration as its class states it, unchecked."""

    code: str | None
    name: str | None
    abstract: bool
    parents: tuple[EntityTypeMeta, ...]
    """The entity types among the class's bases. A valid declaration has at most one."""
    order: int
    """When the class was created, so that the catalog keeps the declarations in their order."""


class EntityTypeMeta(type):
    """Reads an entity type's `Meta` when its class is created."""

    _meta: EntityTypeOptions

    def __new__(
        mcs, name: str, bases: tuple[type, ...], namespace: dict[str, Any], **kwargs: Any
    ) -> EntityTypeMeta:
        cls = super().__new__(mcs, name, bases, namespace, **kwargs)
        meta = namespace.get("Meta")
        cls._meta = EntityTypeOptions(
            code=getattr(meta, "code", None),
            name=getattr(meta, "name", None),
            abstract=bool(getattr(meta, "abstract", False)),
            parents=tuple(
                base for base in bases if isinstance(base, EntityTypeMeta) and is_declaration(base)
            ),
            order=next(_creation_order),
        )
        return cls


def is_declaration(value: object) -> bool:
    """Whether `value` is a project's entity type class (not `EntityType` itself)."""
    return isinstance(value, EntityTypeMeta) and value is not EntityType


class EntityType(metaclass=EntityTypeMeta):
    """The base class of a project's entity types."""
