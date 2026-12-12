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

`Region.objects` reads the registry's regions (see `combupy.query`), each an instance of `Region`.

A hierarchy is a subclass of `Hierarchy`, whose `Meta` lists its rules as (parent type, child type)
pairs, with None as the parent type of a root type::

    class GeoAdmin(models.Hierarchy):
        class Meta:
            code = "geo_admin"
            name = "Administrative divisions"
            rules = [(None, Country), (Country, Region)]

A rule matches subtypes on both sides. A subclass of `HierarchyRules` adds rules to a hierarchy
that another module declares::

    class SitesInCommunes(models.HierarchyRules):
        class Meta:
            hierarchy = GeoAdmin
            rules = [(Commune, Site)]

Entity types and hierarchies in rules may be given as their classes or their codes.
`GeoAdmin.objects` reads the hierarchy's edges and trees (see `combupy.hierarchies`).
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from combupy.hierarchies import HierarchyManager
    from combupy.periods import Period
    from combupy.query import Manager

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


class ManagerDescriptor:
    """Gives each entity type class its manager, `<EntityType>.objects`."""

    def __get__[E: EntityType](self, instance: E | None, owner: type[E]) -> Manager[E]:
        from combupy.query import Manager

        if instance is not None:
            raise AttributeError("objects is reached through an entity type's class")
        return Manager(owner)


class EntityType(metaclass=EntityTypeMeta):
    """The base class of a project's entity types.

    An instance is an entity of the type, as a read found it.
    """

    objects = ManagerDescriptor()

    id: int
    """The entity's id, which never changes."""
    key: str
    """The entity's key: permanent, human-readable and unique in the registry."""
    name: str
    """The name its highest-priority claim gives it."""
    lifetime: Period
    """When it exists: from its claims' earliest start to their latest end."""

    def __init__(self, *, id: int, key: str, name: str, lifetime: Period) -> None:
        self.id = id
        self.key = key
        self.name = name
        self.lifetime = lifetime

    def __eq__(self, other: object) -> bool:
        return isinstance(other, EntityType) and type(other) is type(self) and other.id == self.id

    def __hash__(self) -> int:
        return hash(self.id)

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.key}>"


type EntityTypeRef = EntityTypeMeta | str
"""An entity type, as its class or its code."""


@dataclass(frozen=True)
class HierarchyOptions:
    """A hierarchy's declaration as its class states it, unchecked."""

    code: str | None
    name: str | None
    description: str
    rules: object
    """The (parent type, child type) pairs, each type an `EntityTypeRef` (None: a root type)."""
    order: int


class HierarchyMeta(type):
    """Reads a hierarchy's `Meta` when its class is created."""

    _meta: HierarchyOptions

    def __new__(
        mcs, name: str, bases: tuple[type, ...], namespace: dict[str, Any], **kwargs: Any
    ) -> HierarchyMeta:
        cls = super().__new__(mcs, name, bases, namespace, **kwargs)
        meta = namespace.get("Meta")
        cls._meta = HierarchyOptions(
            code=getattr(meta, "code", None),
            name=getattr(meta, "name", None),
            description=getattr(meta, "description", ""),
            rules=getattr(meta, "rules", ()),
            order=next(_creation_order),
        )
        return cls


class HierarchyManagerDescriptor:
    """Gives each hierarchy class its manager, `<Hierarchy>.objects`."""

    def __get__(self, instance: Hierarchy | None, owner: type[Hierarchy]) -> HierarchyManager:
        from combupy.hierarchies import HierarchyManager

        if instance is not None:
            raise AttributeError("objects is reached through a hierarchy's class")
        return HierarchyManager(owner)


class Hierarchy(metaclass=HierarchyMeta):
    """The base class of a project's hierarchies: named trees of entities that change over time."""

    objects = HierarchyManagerDescriptor()


@dataclass(frozen=True)
class HierarchyRulesOptions:
    """A declaration of more rules for a hierarchy, as its class states it, unchecked."""

    hierarchy: HierarchyMeta | str | None
    rules: object
    order: int


class HierarchyRulesMeta(type):
    """Reads the `Meta` of a declaration of hierarchy rules when its class is created."""

    _meta: HierarchyRulesOptions

    def __new__(
        mcs, name: str, bases: tuple[type, ...], namespace: dict[str, Any], **kwargs: Any
    ) -> HierarchyRulesMeta:
        cls = super().__new__(mcs, name, bases, namespace, **kwargs)
        meta = namespace.get("Meta")
        cls._meta = HierarchyRulesOptions(
            hierarchy=getattr(meta, "hierarchy", None),
            rules=getattr(meta, "rules", ()),
            order=next(_creation_order),
        )
        return cls


class HierarchyRules(metaclass=HierarchyRulesMeta):
    """The base class of declarations that add rules to a hierarchy, such as one that another
    module declares."""
