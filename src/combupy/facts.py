"""What datasets state: the dataset itself, its facts, and a desired state that holds them all.

A desired state is written with references as keys and with instants as the user writes them
(`InstantLike`). Sync normalizes it before planning (see `combupy.sync.normalize`): instants
become UTC datetimes and entity types become codes, so the plan and the registry's state hold
normalized facts of the same classes.

Every kind of fact has the shape of `Fact`, which sync relies on to normalize, plan and check
facts of any kind alike.

To add a kind of fact (attribute versions, edges, relations, aliases):

1. write its class here, a frozen dataclass with the shape of `Fact`;
2. give `DesiredState` a field for it, a sequence of that class with `metadata=facts_of(<class>)`;
3. store it with a `FactTable` (see `combupy.sync.fact_table`);
4. add its rules to `combupy.rules`.

Normalizing, planning and `no_delete` then cover it.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Protocol

from combupy.models import EntityTypeMeta, HierarchyMeta, RelationMeta
from combupy.periods import InstantLike, Period

type DatasetKind = Literal["curated", "source", "derived"]


@dataclass(frozen=True)
class Dataset:
    """A source of facts: a curated folder, a loader or a derivation.

    Priority decides what readers see when datasets disagree: the lowest number wins, and ties go
    to the dataset key that sorts first. Plain dates in the dataset's facts are local days in its
    time zone, or in the TIME_ZONE setting when it has none.
    """

    key: str
    kind: DatasetKind
    priority: int = 0
    timezone: str | None = None
    description: str = ""


class Fact(Protocol):
    """What every kind of fact has: an identity, values, and a validity period."""

    @property
    def identity(self) -> tuple[object, ...]:
        """What the fact is about: versions with the same identity are versions of one fact."""

    @property
    def values(self) -> tuple[object, ...]:
        """What the fact says: it tells an unchanged version from a changed one."""

    @property
    def start(self) -> InstantLike | None:
        """The start of the validity period, None for an open start."""

    @property
    def end(self) -> InstantLike | None:
        """The end of the validity period, None for an open end."""

    @property
    def period(self) -> Period:
        """The validity period, once the fact is normalized."""

    @property
    def subject(self) -> str:
        """What a message about the fact names first, such as an entity's key."""

    def normalized(self, start: datetime | None, end: datetime | None) -> Fact:
        """The same fact from `start` to `end`, with its references in normalized form."""


@dataclass(frozen=True)
class Claim:
    """A dataset's statement that an entity exists, with the name and lifetime it gives it.

    `type` is the entity type, as its class or its code.
    """

    key: str
    type: EntityTypeMeta | str
    name: str
    start: InstantLike | None = None
    end: InstantLike | None = None

    @property
    def identity(self) -> tuple[str, ...]:
        return (self.key,)

    @property
    def subject(self) -> str:
        return self.key

    @property
    def values(self) -> tuple[object, ...]:
        return (self.type_code, self.name)

    @property
    def type_code(self) -> str:
        return self.type if isinstance(self.type, str) else str(self.type._meta.code)

    @property
    def period(self) -> Period:
        """The claimed lifetime, once normalized."""
        return period(self.start, self.end)

    lifetime = period

    def normalized(self, start: datetime | None, end: datetime | None) -> Claim:
        return Claim(self.key, self.type_code, self.name, start, end)


@dataclass(frozen=True)
class AttributeVersion:
    """A version of an entity's attributes: their values over one validity period.

    `type` is the entity type that declares the attributes, as its class or its code: the
    entity's own type or a type above it. A version holds the attributes of that one type (its
    table's columns), so an entity of a subtype has versions for each type of its lineage. An
    attribute left out, or None, is null.

    Before sync normalizes the version, `attributes` may hold any value the attribute's type
    reads (see `combupy.models.Attribute.to_python`). Afterwards they are of its Python type.
    """

    key: str
    type: EntityTypeMeta | str
    attributes: Mapping[str, object] = field(default_factory=dict)
    start: InstantLike | None = None
    end: InstantLike | None = None

    def __post_init__(self) -> None:
        values = {name: value for name, value in self.attributes.items() if value is not None}
        object.__setattr__(self, "attributes", values)

    def __hash__(self) -> int:
        return hash((self.key, self.type_code, self.values, self.start, self.end))

    @property
    def identity(self) -> tuple[str, ...]:
        return (self.type_code, self.key)

    @property
    def subject(self) -> str:
        return self.key

    @property
    def values(self) -> tuple[tuple[str, object], ...]:
        return tuple(sorted(self.attributes.items()))

    @property
    def type_code(self) -> str:
        return self.type if isinstance(self.type, str) else str(self.type._meta.code)

    @property
    def period(self) -> Period:
        """The validity period, once normalized."""
        return period(self.start, self.end)

    def normalized(self, start: datetime | None, end: datetime | None) -> AttributeVersion:
        return AttributeVersion(self.key, self.type_code, self.attributes, start, end)


@dataclass(frozen=True)
class Alias:
    """A dataset's statement that, during a validity period, `code` in another system's `scheme`
    means the entity `key`.

    A code means one entity at a time, across all datasets: the versions of a (scheme, code)
    never overlap, whichever datasets state them.
    """

    key: str
    scheme: str
    code: str
    start: InstantLike | None = None
    end: InstantLike | None = None

    @property
    def identity(self) -> tuple[str, ...]:
        return (self.scheme, self.code)

    @property
    def subject(self) -> str:
        return self.key

    @property
    def values(self) -> tuple[object, ...]:
        return (self.key,)

    @property
    def period(self) -> Period:
        return period(self.start, self.end)

    def normalized(self, start: datetime | None, end: datetime | None) -> Alias:
        return Alias(self.key, self.scheme, self.code, start, end)


def period(start: InstantLike | None, end: InstantLike | None) -> Period:
    """The period of a normalized fact."""
    assert isinstance(start, datetime | None), start
    assert isinstance(end, datetime | None), end
    return Period(start, end)


@dataclass(frozen=True)
class Edge:
    """A dataset's statement that, during a validity period, the entity `child` sits under the
    entity `parent` in a hierarchy. With no parent, the child is a root.

    `hierarchy` is the hierarchy, as its class or its code. `child` and `parent` are keys. A
    child's edges in one hierarchy are versions of one fact: one parent at a time.
    """

    hierarchy: HierarchyMeta | str
    child: str
    parent: str | None
    start: InstantLike | None = None
    end: InstantLike | None = None

    @property
    def identity(self) -> tuple[str, ...]:
        return (self.hierarchy_code, self.child)

    @property
    def subject(self) -> str:
        return self.child

    @property
    def values(self) -> tuple[object, ...]:
        return (self.parent,)

    @property
    def hierarchy_code(self) -> str:
        if isinstance(self.hierarchy, str):
            return self.hierarchy
        return str(self.hierarchy._meta.code)

    @property
    def period(self) -> Period:
        """The validity period, once normalized."""
        return period(self.start, self.end)

    def normalized(self, start: datetime | None, end: datetime | None) -> Edge:
        return Edge(self.hierarchy_code, self.child, self.parent, start, end)


@dataclass(frozen=True)
class RelationVersion:
    """A version of a relation between entities: one dataset's values for them over one validity
    period.

    `relation` is the relation, as its class or its code. `entities` holds the key of the entity in
    each of its entity columns, and `columns` the values of its other columns, by name. The
    entities identify the version: a dataset's versions of a relation between the same entities
    never overlap. A column left out, or None, is null.

    Before sync normalizes the version, `columns` may hold any value the column's type reads (see
    `combupy.models.Attribute.to_python`). Afterwards they are of its Python type.
    """

    relation: RelationMeta | str
    entities: Mapping[str, str] = field(default_factory=dict)
    columns: Mapping[str, object] = field(default_factory=dict)
    start: InstantLike | None = None
    end: InstantLike | None = None

    def __post_init__(self) -> None:
        for name in ("entities", "columns"):
            stated = getattr(self, name).items()
            object.__setattr__(self, name, {k: v for k, v in stated if v is not None})

    def __hash__(self) -> int:
        return hash((self.identity, self.values, self.start, self.end))

    @property
    def identity(self) -> tuple[object, ...]:
        return (self.relation_code, *sorted(self.entities.items()))

    @property
    def subject(self) -> str:
        entities = ", ".join(f"{name}={key}" for name, key in self.entities.items())
        return f"{self.relation_code}({entities})"

    @property
    def values(self) -> tuple[tuple[str, object], ...]:
        return tuple(sorted(self.columns.items()))

    @property
    def relation_code(self) -> str:
        if isinstance(self.relation, str):
            return self.relation
        return str(self.relation._meta.code)

    @property
    def period(self) -> Period:
        """The validity period, once normalized."""
        return period(self.start, self.end)

    def normalized(self, start: datetime | None, end: datetime | None) -> RelationVersion:
        return RelationVersion(self.relation_code, self.entities, self.columns, start, end)


def facts_of(kind: type[Fact]) -> Mapping[str, type[Fact]]:
    """The metadata of a `DesiredState` field that holds facts of the class `kind`."""
    return {"facts": kind}


@dataclass(frozen=True)
class DesiredState:
    """Everything one dataset states, as it should stand in the registry."""

    dataset: Dataset
    claims: Sequence[Claim] = field(default=(), metadata=facts_of(Claim))
    attributes: Sequence[AttributeVersion] = field(default=(), metadata=facts_of(AttributeVersion))
    edges: Sequence[Edge] = field(default=(), metadata=facts_of(Edge))
    aliases: Sequence[Alias] = field(default=(), metadata=facts_of(Alias))
    relations: Sequence[RelationVersion] = field(default=(), metadata=facts_of(RelationVersion))

    def facts(self) -> list[Fact]:
        """Every fact the dataset states, kind by kind in the order of the fields."""
        facts: list[Fact] = []
        for name in _fields_of_facts().values():
            facts.extend(getattr(self, name))
        return facts

    def with_facts(self, facts: Iterable[Fact]) -> DesiredState:
        """The same dataset, stating exactly `facts`, each in its kind's field."""
        fields = _fields_of_facts()
        kinds: dict[str, list[Fact]] = {name: [] for name in fields.values()}
        for fact in facts:
            kinds[fields[type(fact)]].append(fact)
        changes: dict[str, Any] = {name: tuple(kind) for name, kind in kinds.items()}
        return dataclasses.replace(self, **changes)


def _fields_of_facts() -> dict[type, str]:
    """The name of the `DesiredState` field for each kind of fact, by the kind's class."""
    return {
        f.metadata["facts"]: f.name
        for f in dataclasses.fields(DesiredState)
        if "facts" in f.metadata
    }
