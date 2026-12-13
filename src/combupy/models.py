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

An entity type declares its attributes in its class body, each with its type::

    class Site(Facility):
        capacity_mw = models.Numeric(null=True)
        status = models.Text()

A subtype adds its attributes to those of its parent type: a solar site has a site's attributes
and its own. Each entity type that declares attributes gets a table of its own, which holds only
the attributes it declares.

A code table is a subclass of `CodeTable`, whose `Meta` lists its codes with their names, as
(code, name) pairs or as a mapping of names by code. A `Code` attribute takes its values from a
code table, and a `Reference` attribute names another entity of a required entity type (or of a
subtype of it)::

    class Technology(models.CodeTable):
        class Meta:
            code = "technology"
            codes = [("solar", "Solar PV"), ("wind", "Wind")]

    class Machine(Facility):
        technology = models.Code(Technology)
        backs_up = models.Reference(Facility, null=True)

Versions and reads give a code attribute's code and a reference attribute's entity key. Code
tables and entity types may be given as their classes or their codes. Migrations insert, rename
and remove the codes as the code table's rows.

`Region.objects` reads the registry's regions (see `combupy.query`), each an instance of `Region`
with the attributes in force at the instant.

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

A relation is a subclass of `Relation`: a link between several entities that a hierarchy can't
hold, such as a line's two ends or an ownership share. Its `Reference` columns are its entity
columns, each with a required entity type; its other columns are typed like attributes::

    class Supply(models.Relation):
        machine = models.Reference(Machine)
        site = models.Reference(Site)
        share = models.Numeric()

        class Meta:
            code = "supply"

A dataset's versions of a relation between the same entities never overlap. `Supply.objects`
reads every dataset's rows (see `combupy.relations`).
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, ClassVar, Self, overload

from combupy.periods import InstantLike, PeriodError, instant

if TYPE_CHECKING:
    from combupy.facts import AttributeVersion, Claim, Dataset
    from combupy.hierarchies import HierarchyManager
    from combupy.periods import Period
    from combupy.query import Manager
    from combupy.relations import RelationManager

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
    attributes: tuple[Attribute[Any], ...] = ()
    """The attributes the class body declares, in their order (not its parent type's)."""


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
            attributes=tuple(value for value in namespace.values() if isinstance(value, Attribute)),
        )
        return cls


def is_declaration(value: object) -> bool:
    """Whether `value` is a project's entity type class (not `EntityType` itself)."""
    return isinstance(value, EntityTypeMeta) and value is not EntityType


class Attribute[T]:
    """An attribute's declaration, in an entity type's class body. Subclasses give its type.

    On an entity read from the registry, the attribute is its value in force at the read's
    instant, or None when no version is in force (or the version leaves it null).
    """

    kind: ClassVar[str]
    """The attribute's type, as the catalog names it (text, integer, numeric, ...)."""
    expected: ClassVar[str]
    """What a value must be, as a message says it."""

    def __init__(self, *, null: bool = False) -> None:
        self.null = null
        """Whether a version may leave the attribute out (or None). By default it may not."""
        self.name = ""
        """The attribute's name: its name in the class body."""

    def __set_name__(self, owner: type, name: str) -> None:
        self.name = name

    @overload
    def __get__(self, instance: None, owner: type) -> Self: ...

    @overload
    def __get__(self, instance: object, owner: type) -> T | None: ...

    def __get__(self, instance: object | None, owner: type) -> Self | T | None:
        if instance is None:
            return self
        return None  # An entity read without a version of the attribute in force.

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.name}>"

    @property
    def column(self) -> str:
        """The column of its attribute table that holds it: its name, unless it holds an id."""
        return self.name

    def to_python(self, value: object, time_zone: str) -> T:
        """`value` as the attribute's Python type. Raises `ValueError` naming what is wrong.

        Strings are read as a data file writes them. An instant in a string, a date or a naive
        datetime is local to `time_zone`.
        """
        try:
            converted = self._convert(value, time_zone)
        except (ArithmeticError, PeriodError, TypeError, ValueError):
            converted = None
        if converted is None:
            raise ValueError(f"{value!r} is not {self.expected}")
        return converted

    def _convert(self, value: object, time_zone: str) -> T | None:
        """`value` converted, or None if it isn't a value of the attribute's type."""
        raise NotImplementedError


class Text(Attribute[str]):
    """A text attribute."""

    kind = "text"
    expected = "text"

    def _convert(self, value: object, time_zone: str) -> str | None:
        return value if isinstance(value, str) else None


class Integer(Attribute[int]):
    """A whole number attribute."""

    kind = "integer"
    expected = "a whole number"

    def _convert(self, value: object, time_zone: str) -> int | None:
        if isinstance(value, str):
            return int(value)
        return value if isinstance(value, int) and not isinstance(value, bool) else None


class Numeric(Attribute[Decimal]):
    """An exact decimal number attribute, read as a `Decimal`."""

    kind = "numeric"
    expected = "a number"

    def _convert(self, value: object, time_zone: str) -> Decimal | None:
        if isinstance(value, float):
            value = repr(value)  # The shortest decimal that reads back as the float.
        if isinstance(value, str | Decimal) or (
            isinstance(value, int) and not isinstance(value, bool)
        ):
            number = Decimal(value)
            return number if number.is_finite() else None
        return None


class Float(Attribute[float]):
    """A floating-point number attribute (double precision)."""

    kind = "float"
    expected = "a number"

    def _convert(self, value: object, time_zone: str) -> float | None:
        if isinstance(value, bool):
            return None
        return float(value) if isinstance(value, str | int | float | Decimal) else None


class Boolean(Attribute[bool]):
    """A true-or-false attribute."""

    kind = "boolean"
    expected = "true or false"

    def _convert(self, value: object, time_zone: str) -> bool | None:
        if isinstance(value, str):
            return {"true": True, "false": False}.get(value.lower())
        return value if isinstance(value, bool) else None


class Date(Attribute[date]):
    """A calendar date attribute (a day, with no time zone)."""

    kind = "date"
    expected = "a date"

    def _convert(self, value: object, time_zone: str) -> date | None:
        if isinstance(value, str):
            return date.fromisoformat(value) if len(value) == 10 else None
        return value if isinstance(value, date) and not isinstance(value, datetime) else None


class Timestamp(Attribute[datetime]):
    """An instant attribute, read in UTC. A plain date is the start of that local day."""

    kind = "timestamp"
    expected = "a date or a timestamp"

    def _convert(self, value: object, time_zone: str) -> datetime | None:
        if isinstance(value, str | date):
            moment: InstantLike = value
            return instant(moment, time_zone)
        return None


class Code(Attribute[str]):
    """An attribute whose value is one of a code table's codes, such as a generation technology.

    `table` is the code table, as its class or its code. Versions, reads and data files give the
    code itself. Its column, `<name>_id`, holds the id of the code's row.
    """

    kind = "code"
    expected = "a code"

    def __init__(self, table: CodeTableRef, *, null: bool = False) -> None:
        super().__init__(null=null)
        self.table = table
        """The code table, as its class or its code."""

    @property
    def table_code(self) -> str:
        """The code table's code, which is its table's name."""
        if isinstance(self.table, CodeTableMeta):
            return str(self.table._meta.code)
        return str(self.table)

    @property
    def column(self) -> str:
        return f"{self.name}_id"

    def _convert(self, value: object, time_zone: str) -> str | None:
        return value if isinstance(value, str) else None


class Reference(Attribute[str]):
    """An attribute whose value is another entity, of a required entity type or a subtype of it.

    `to` is the required entity type, as its class or its code. Versions, reads and data files
    give the entity's key. Its column, `<name>_id`, holds the entity's id.
    """

    kind = "reference"
    expected = "an entity's key"

    def __init__(self, to: EntityTypeRef, *, null: bool = False) -> None:
        super().__init__(null=null)
        self.to = to
        """The required entity type, as its class or its code."""

    @property
    def type_code(self) -> str:
        """The required entity type's code."""
        return str(self.to._meta.code) if isinstance(self.to, EntityTypeMeta) else str(self.to)

    @property
    def column(self) -> str:
        return f"{self.name}_id"

    def _convert(self, value: object, time_zone: str) -> str | None:
        return value if isinstance(value, str) else None


class DoesNotExist(LookupError):
    """A `get` found no entity. Also reached as `<EntityType>.DoesNotExist`."""


class MultipleEntitiesReturned(LookupError):
    """A `get` found several entities. Also reached as `<EntityType>.MultipleEntitiesReturned`."""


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
    DoesNotExist = DoesNotExist
    MultipleEntitiesReturned = MultipleEntitiesReturned

    id: int
    """The entity's id, which never changes."""
    key: str
    """The entity's key: permanent, human-readable and unique in the registry."""
    name: str
    """The name its highest-priority claim gives it."""
    lifetime: Period
    """When it exists: from its claims' earliest start to their latest end."""

    def __init__(
        self, *, id: int, key: str, name: str, lifetime: Period, **attributes: object
    ) -> None:
        self.id = id
        self.key = key
        self.name = name
        self.lifetime = lifetime
        for attribute, value in attributes.items():
            setattr(self, attribute, value)

    def claims(self) -> list[tuple[Dataset, Claim]]:
        """Every dataset's claim of the entity, each with its dataset, the winning claim first."""
        from combupy.query import claims_of

        return claims_of(self)

    def attribute_versions(self) -> list[tuple[Dataset, AttributeVersion]]:
        """Every dataset's versions of the entity's attributes, each with its dataset, whether
        readers see them or not: type by type (the root type first), then by start, then in the
        order datasets win."""
        from combupy.query import attribute_versions_of

        return attribute_versions_of(self)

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


@dataclass(frozen=True)
class CodeTableOptions:
    """A code table's declaration as its class states it, unchecked."""

    code: str | None
    codes: object
    """The (code, name) pairs, or a mapping of names by code."""
    order: int


class CodeTableMeta(type):
    """Reads a code table's `Meta` when its class is created."""

    _meta: CodeTableOptions

    def __new__(
        mcs, name: str, bases: tuple[type, ...], namespace: dict[str, Any], **kwargs: Any
    ) -> CodeTableMeta:
        cls = super().__new__(mcs, name, bases, namespace, **kwargs)
        meta = namespace.get("Meta")
        cls._meta = CodeTableOptions(
            code=getattr(meta, "code", None),
            codes=getattr(meta, "codes", ()),
            order=next(_creation_order),
        )
        return cls


class CodeTable(metaclass=CodeTableMeta):
    """The base class of a project's code tables: fixed reference lists of codes, each with a
    name, that `Code` attributes take their values from."""


type CodeTableRef = CodeTableMeta | str
"""A code table, as its class or its code."""


@dataclass(frozen=True)
class RelationOptions:
    """A relation's declaration as its class states it, unchecked."""

    code: str | None
    columns: tuple[Attribute[Any], ...]
    """The columns the class body declares, in their order: `Reference` columns are its entity
    columns."""
    order: int


class RelationMeta(type):
    """Reads a relation's `Meta` and columns when its class is created."""

    _meta: RelationOptions

    def __new__(
        mcs, name: str, bases: tuple[type, ...], namespace: dict[str, Any], **kwargs: Any
    ) -> RelationMeta:
        cls = super().__new__(mcs, name, bases, namespace, **kwargs)
        meta = namespace.get("Meta")
        cls._meta = RelationOptions(
            code=getattr(meta, "code", None),
            columns=tuple(value for value in namespace.values() if isinstance(value, Attribute)),
            order=next(_creation_order),
        )
        return cls


class RelationManagerDescriptor:
    """Gives each relation class its manager, `<Relation>.objects`."""

    def __get__[R: Relation](self, instance: R | None, owner: type[R]) -> RelationManager[R]:
        from combupy.relations import RelationManager

        if instance is not None:
            raise AttributeError("objects is reached through a relation's class")
        return RelationManager(owner)


class Relation(metaclass=RelationMeta):
    """The base class of a project's relations: typed, time-bound links between several entities.

    An instance is one dataset's version of the relation, as a read found it: its entity columns
    hold the entities' keys, and its other columns their values.
    """

    objects = RelationManagerDescriptor()

    dataset: Dataset
    """The dataset that states the version."""
    period: Period
    """The version's validity period."""

    def __init__(self, *, dataset: Dataset, period: Period, **columns: object) -> None:
        self.dataset = dataset
        self.period = period
        for column, value in columns.items():
            setattr(self, column, value)

    def __repr__(self) -> str:
        columns = " ".join(
            f"{column.name}={getattr(self, column.name)}" for column in type(self)._meta.columns
        )
        return f"<{type(self).__name__} {columns} {self.period} {self.dataset.key}>"


type RelationRef = RelationMeta | str
"""A relation, as its class or its code."""
