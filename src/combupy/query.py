"""Reading the registry: managers and querysets per entity type, and the `as_of` context::

    Region.objects.as_of("2019-01-01")      # the regions existing then
    with combupy.as_of("2019-01-01"):
        Region.objects.all()                # the same
    Commune.objects.as_of("2019-01-01").by_alias("cl.cut", "16101")   # the commune coded so then
    Site.objects.filter(status="operating", capacity_mw__gte=100).order_by("-capacity_mw")
    Site.objects.get(key="cl.site.s")

A read looks at one as-of instant: the one it was given, else the innermost `combupy.as_of`'s,
else now. An entity type reads its own entities and those of its subtypes, each as an instance of
its own type's class, ordered by key. A slice of a read, such as `[:100]`, reads only those
entities. `entities` starts a read from an entity type's code, `entity` reads one entity by
its id, whatever its type, and `by_alias` the entity an alias meant, whatever its type::

    entities("site").as_of("2019-01-01")    # as Site.objects.as_of("2019-01-01")
    entity(7, "2019-01-01")                 # the entity 7, as an instance of its own type
    by_alias("cl.cut", "16101", "2019-01-01")   # the entity coded so then, or None

Each entity comes with the attributes of its type and of the types above it, as they stand at the
instant. For each of those types, a reader sees the whole version of the dataset with the lowest
priority number (ties go to the dataset key that sorts first), never a version mixed from several
datasets. Each type's version is resolved on its own, so a region may read its administrative
area attributes from one dataset and its own from another. An attribute with no version in force
is None. A `Code` attribute reads as its code, and a `Reference` attribute as the key of the
entity it names.

Filters and ordering name `id`, `key`, `name`, or an attribute of the queried type or a type
above it. A filter is `<name>=value` or `<name>__<lookup>=value`, with a lookup of `LOOKUPS`.

To add a read option, give `QuerySet` a method that returns a clone with the option set, and
apply the option in `QuerySet._query`.
"""

from __future__ import annotations

import dataclasses
import operator
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, cast

import sqlalchemy as sa
from sqlalchemy.sql.selectable import LateralFromClause

from combupy.facts import AttributeVersion, Claim, Dataset
from combupy.models import Attribute, DoesNotExist
from combupy.periods import InstantLike, Period
from combupy.registry import Registry, current
from combupy.schema.tables import is_id

if TYPE_CHECKING:
    from combupy.models import EntityType

_as_of: ContextVar[InstantLike | None] = ContextVar("combupy.as_of", default=None)

type Column = sa.ColumnElement[Any]

LOOKUPS: Mapping[str, Callable[[Column, Any], sa.ColumnElement[bool]]] = {
    "exact": operator.eq,
    "lt": operator.lt,
    "lte": operator.le,
    "gt": operator.gt,
    "gte": operator.ge,
    "in": lambda column, values: column.in_(values),
    "isnull": lambda column, null: column.is_(None) if null else column.is_not(None),
}
"""The lookups a filter may use. `in` takes a collection of values, and `isnull` takes a bool."""


class QueryError(ValueError):
    """A read names something its entity type doesn't have, or a value it can't compare."""


@contextmanager
def as_of(instant: InstantLike) -> Iterator[None]:
    """Make `instant` the as-of instant of every read inside the block that doesn't name one.

    A plain date is the start of that local day in TIME_ZONE.
    """
    token = _as_of.set(instant)
    try:
        yield
    finally:
        _as_of.reset(token)


def _written(at: datetime, given: InstantLike | None) -> str:
    """The instant `at`, which a read was `given`, as a message writes it: in the time zone of
    an instant given with one, such as a request's, else in UTC."""
    if isinstance(given, datetime) and given.tzinfo is not None:
        at = at.astimezone(given.tzinfo)
    return at.isoformat()


def current_instant(instant: InstantLike | None = None) -> InstantLike | None:
    """The as-of instant a read looks at: `instant` if given, else the innermost `as_of`'s, else
    None, which means now when the read runs."""
    return instant if instant is not None else _as_of.get()


@dataclass(frozen=True)
class QuerySet[E: EntityType]:
    """Entities of an entity type (subtypes included) at an as-of instant, read when iterated."""

    entity_type: type[E]
    instant: InstantLike | None = None
    """None: now, when the query runs."""
    aliased: tuple[str, str] | None = None
    """(scheme, code): only the entity that this alias meant at the instant."""
    filters: tuple[tuple[str, object], ...] = ()
    """(`<name>__<lookup>`, value) pairs, which every entity read matches."""
    ordering: tuple[str, ...] = ()
    """The names to order by, `-<name>` for descending. The key orders what they leave tied."""

    def as_of(self, instant: InstantLike) -> QuerySet[E]:
        """The same entities as of `instant`."""
        return dataclasses.replace(self, instant=instant)

    def by_alias(self, scheme: str, code: str) -> E | None:
        """The entity among these that `code`, in another system's alias `scheme`, meant at the
        as-of instant, or None. A code means one entity at a time, across all datasets."""
        return next(iter(dataclasses.replace(self, aliased=(scheme, code))), None)

    def filter(self, **lookups: object) -> QuerySet[E]:
        """The entities among these that match every lookup, such as `status="operating"` or
        `capacity_mw__gte=100`. Values are read as the attribute's type reads them."""
        return dataclasses.replace(self, filters=(*self.filters, *lookups.items()))

    def order_by(self, *names: str) -> QuerySet[E]:
        """These entities ordered by `names` (`-<name>` for descending), then by key. Entities
        without a value come last."""
        return dataclasses.replace(self, ordering=names)

    def get(self, **lookups: object) -> E:
        """The one entity among these that matches every lookup, such as `key="cl.site.s"`.

        Raises `DoesNotExist` if none does, and `MultipleEntitiesReturned` if several do.
        """
        registry = current()
        found = dataclasses.replace(self, filters=(*self.filters, *lookups.items()))._fetch(
            registry
        )
        if len(found) == 1:
            return found[0]
        matching = ", ".join(f"{lookup}={value!r}" for lookup, value in lookups.items())
        at = _written(registry.instant(self.instant), self.instant)
        if not found:
            raise self.entity_type.DoesNotExist(
                f"no {self._code()} entity matches {matching} as of {at}"
            )
        raise self.entity_type.MultipleEntitiesReturned(
            f"{len(found)} {self._code()} entities match {matching} as of {at}"
        )

    def __iter__(self) -> Iterator[E]:
        return iter(self._fetch(current()))

    def __getitem__(self, index: slice) -> list[E]:
        """The entities of the slice `index` of these, such as `[:100]` for the first 100, read
        without the rest. Its bounds can't be negative, and it takes no step."""
        return self._fetch(current(), *slice_bounds(index))

    def _code(self) -> str:
        code = self.entity_type._meta.code
        assert code is not None, "EntityType itself has no entities to read"
        return code

    def _fetch(self, registry: Registry, offset: int = 0, limit: int | None = None) -> list[E]:
        catalog = registry.catalog
        query, attributes = self._query(registry)
        with registry.engine.connect() as connection:
            rows = connection.execute(query.offset(offset or None).limit(limit)).all()
        entities = []
        for row in rows:
            lineage = catalog.lineage(row.code)
            values: tuple[object, ...] = tuple(row)[5:]
            entities.append(
                cast(type[E], catalog.entity_types[row.code].declaration)(
                    id=row.id,
                    key=row.key,
                    name=row.name,
                    lifetime=Period.from_range(row.lifetime),
                    **{
                        attribute: value
                        for (table, attribute), value in zip(attributes, values, strict=True)
                        if table in lineage
                    },
                )
            )
        return entities

    def _query(self, registry: Registry) -> tuple[sa.Select[Any], list[tuple[str, str]]]:
        """The query, and the (type, attribute) of each column after the entity's own five."""
        t = registry.tables
        catalog = registry.catalog
        code = self._code()
        at = registry.instant(self.instant)
        query = (
            sa.select(t.entity.c.id, t.entity.c.key, t.entity.c.name, t.entity.c.lifetime)
            .add_columns(t.entity_type.c.code)
            .join_from(t.entity, t.entity_type)
            .where(t.entity_type.c.code.in_(catalog.subtypes(code)))
            .where(t.entity.c.lifetime.contains(at))
        )
        if self.aliased is not None:
            alias = t.entity_alias
            scheme, alias_code = self.aliased
            query = query.join(alias, alias.c.entity_id == t.entity.c.id).where(
                alias.c.scheme == scheme, alias.c.code == alias_code, alias.c.valid.contains(at)
            )
        lineage = catalog.lineage(code)
        columns: dict[str, Column] = {name: t.entity.c[name] for name in ("id", "key", "name")}
        attributes: list[tuple[str, str]] = []
        for table_code in [*reversed(lineage[1:]), *catalog.subtypes(code)]:
            if table_code not in t.attributes:
                continue
            version = _version_in_force(registry, table_code, at)
            query = query.outerjoin(version, sa.true())
            for name in catalog.entity_types[table_code].attributes:
                query = query.add_columns(version.c[name])
                attributes.append((table_code, name))
                if table_code in lineage:
                    columns[name] = version.c[name]
        where = _Where(code, columns, catalog.attributes(code), registry.settings.TIME_ZONE)
        query = query.where(*[where.condition(lookup, value) for lookup, value in self.filters])
        query = query.order_by(
            *[where.order(name) for name in self.ordering], t.entity.c.key.collate("C")
        )
        return query, attributes


def slice_bounds(index: slice) -> tuple[int, int | None]:
    """The offset and the limit (None: no limit) of a read's slice `index`, such as `[:100]`.

    Raises TypeError for a slice with a negative bound or a step, which a read doesn't take.
    """
    start, stop = index.start or 0, index.stop
    if index.step is not None or start < 0 or (stop is not None and stop < 0):
        raise TypeError(f"a queryset takes a slice such as [:100], not {index}")
    return start, None if stop is None else max(stop - start, 0)


def _version_in_force(registry: Registry, code: str, at: datetime) -> LateralFromClause:
    """The winning dataset's version of each entity's attributes of the type `code` at `at`."""
    t = registry.tables
    table = t.attributes[code]
    names = registry.catalog.entity_types[code].attributes
    return (
        sa.select(*[t.attribute_value(code, name) for name in names])
        .join_from(table, t.dataset)
        .where(table.c.entity_id == t.entity.c.id, table.c.valid.contains(at))
        .order_by(*t.dataset_rank())
        .limit(1)
        .lateral(f"{code}_in_force")
    )


@dataclass(frozen=True)
class _Where:
    """Turns a queryset's filters and ordering into SQL, for an entity type's columns."""

    code: str
    columns: Mapping[str, Column]
    attributes: Mapping[str, Attribute[Any]]
    time_zone: str

    def condition(self, lookup: str, value: object) -> sa.ColumnElement[bool]:
        name, _, operation = lookup.partition("__")
        column = self.column(name)
        operation = operation or "exact"
        if operation not in LOOKUPS:
            raise QueryError(f"{lookup}: there is no lookup {operation} ({', '.join(LOOKUPS)})")
        if operation == "in":
            if not isinstance(value, Iterable) or isinstance(value, str | bytes):
                raise QueryError(f"{lookup} needs a collection of values")
            value = [self.typed(lookup, name, each) for each in value]
        elif operation != "isnull":
            value = self.typed(lookup, name, value)
        return LOOKUPS[operation](column, value)

    def order(self, name: str) -> sa.UnaryExpression[Any]:
        column = self.column(name.removeprefix("-"))
        return (column.desc() if name.startswith("-") else column.asc()).nulls_last()

    def column(self, name: str) -> Column:
        if name not in self.columns:
            raise QueryError(f"{self.code} entities have no {name}")
        return self.columns[name]

    def typed(self, lookup: str, name: str, value: object) -> object:
        if value is None or name not in self.attributes:
            return value
        try:
            return self.attributes[name].to_python(value, self.time_zone)
        except ValueError as error:
            raise QueryError(f"{lookup}: {error}") from None


def claims_of(entity: EntityType) -> list[tuple[Dataset, Claim]]:
    """Every dataset's claim of `entity`, each with its dataset, the winning claim first."""
    registry = current()
    t = registry.tables
    claim = t.entity_claim
    query = (
        sa.select(*t.dataset_columns(), t.entity_type.c.code, claim.c.name, claim.c.lifetime)
        .select_from(claim)
        .join(t.dataset, t.dataset.c.id == claim.c.dataset_id)
        .join(t.entity_type, t.entity_type.c.id == claim.c.type_id)
        .where(claim.c.entity_id == entity.id)
        .order_by(*t.dataset_rank())
    )
    with registry.engine.connect() as connection:
        rows = connection.execute(query).all()
    claims = []
    for *dataset, code, name, lifetime in rows:
        period = Period.from_range(lifetime)
        claims.append((Dataset(*dataset), Claim(entity.key, code, name, period.start, period.end)))
    return claims


def attribute_versions_of(entity: EntityType) -> list[tuple[Dataset, AttributeVersion]]:
    """Every dataset's versions of `entity`'s attributes, each with its dataset: type by type of
    its lineage (the root type first), then by start (an open start first), then by rank."""
    registry = current()
    t = registry.tables
    code = type(entity)._meta.code
    assert code is not None
    versions = []
    with registry.engine.connect() as connection:
        for table_code in reversed(registry.catalog.lineage(code)):
            if table_code not in t.attributes:
                continue
            table = t.attributes[table_code]
            names = list(registry.catalog.entity_types[table_code].attributes)
            query = (
                sa.select(*t.dataset_columns(), table.c.valid)
                .add_columns(*[t.attribute_value(table_code, name) for name in names])
                .join_from(table, t.dataset)
                .where(table.c.entity_id == entity.id)
                .order_by(sa.func.lower(table.c.valid).nulls_first(), *t.dataset_rank())
            )
            for row in connection.execute(query):
                dataset = Dataset(*row[:5])
                period = Period.from_range(row[5])
                values = dict(zip(names, row[6:], strict=True))
                version = AttributeVersion(entity.key, table_code, values, period.start, period.end)
                versions.append((dataset, version))
    return versions


def entities(code: str) -> Manager[EntityType]:
    """The manager of the entity type `code`, as `<EntityType>.objects` is its class's: where reads
    of the type start when only its code is at hand, such as `entities("site").as_of(...)`.

    Raises `LookupError` for a code the catalog doesn't have.
    """
    catalog = current().catalog
    if code not in catalog.entity_types:
        raise LookupError(f"there is no entity type {code}")
    return Manager(cast(type["EntityType"], catalog.entity_types[code].declaration))


def entity(id: int, instant: InstantLike | None = None) -> EntityType:
    """The entity `id`, whatever its type, as it stands at `instant` (default: the innermost
    `combupy.as_of`'s instant, or now): an instance of its own type's class, as a read of its type
    gives it.

    Raises `DoesNotExist` for an id that names no entity, and for an entity that doesn't exist at
    the instant.
    """
    registry = current()
    t = registry.tables
    query = sa.select(t.entity_type.c.code).join_from(t.entity, t.entity_type)
    with registry.engine.connect() as connection:
        code = connection.execute(query.where(is_id(t.entity.c.id, id))).scalar_one_or_none()
    if code is None:
        raise DoesNotExist(f"there is no entity {id}")
    declaration = cast(type["EntityType"], registry.catalog.entity_types[code].declaration)
    return QuerySet(declaration, current_instant(instant)).get(id=id)


def by_alias(scheme: str, code: str, instant: InstantLike | None = None) -> EntityType | None:
    """The entity that `code`, in another system's alias `scheme`, meant at `instant` (default:
    the innermost `combupy.as_of`'s instant, or now), whatever its type: an instance of its own
    type's class, as a read of its type gives it. None if the code meant no entity then.

    A code means one entity at a time, across all datasets, and may pass from one entity to
    another over time, even to an entity of another type. Raises `LookupError` for a scheme that
    no alias has, at any time.
    """
    registry = current()
    t = registry.tables
    alias = t.entity_alias
    at = registry.instant(current_instant(instant))
    query = (
        sa.select(t.entity_type.c.code)
        .join_from(alias, t.entity, alias.c.entity_id == t.entity.c.id)
        .join(t.entity_type)
        .where(alias.c.scheme == scheme, alias.c.code == code, alias.c.valid.contains(at))
    )
    with registry.engine.connect() as connection:
        type_code = connection.execute(query).scalar_one_or_none()
        if type_code is None:
            used = sa.exists().where(alias.c.scheme == scheme)
            if not connection.execute(sa.select(used)).scalar():
                raise LookupError(f"there is no alias scheme {scheme}")
            return None
    declaration = cast(type["EntityType"], registry.catalog.entity_types[type_code].declaration)
    return QuerySet(declaration, at).by_alias(scheme, code)


class Manager[E: EntityType]:
    """`<EntityType>.objects`: where reads of an entity type start."""

    def __init__(self, entity_type: type[E]) -> None:
        self.entity_type = entity_type

    def all(self) -> QuerySet[E]:
        """The entities existing at the as-of instant of the innermost `combupy.as_of`, or now."""
        return QuerySet(self.entity_type, current_instant())

    def as_of(self, instant: InstantLike) -> QuerySet[E]:
        """The entities existing at `instant`."""
        return QuerySet(self.entity_type, instant)

    def by_alias(self, scheme: str, code: str) -> E | None:
        """The entity that `code`, in the alias `scheme`, means at the as-of instant of the
        innermost `combupy.as_of`, or now; None if it means none of these entities."""
        return self.all().by_alias(scheme, code)

    def filter(self, **lookups: object) -> QuerySet[E]:
        """The entities that match every lookup (see `QuerySet.filter`)."""
        return self.all().filter(**lookups)

    def order_by(self, *names: str) -> QuerySet[E]:
        """The entities ordered by `names` (see `QuerySet.order_by`)."""
        return self.all().order_by(*names)

    def get(self, **lookups: object) -> E:
        """The one entity that matches every lookup (see `QuerySet.get`)."""
        return self.all().get(**lookups)
