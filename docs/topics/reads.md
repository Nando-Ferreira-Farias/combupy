---
description: Reading the registry as of an instant - entities with their attributes, filters and ordering, which dataset readers see, hierarchies, aliases, relations and every dataset's versions.
---

# Reading the registry

Every read of the registry looks at one instant, its **as-of instant**, and sees the facts in force
then, according to the best dataset. This guide describes the reads; the
{doc}`reference </reference/api>` gives their exact signatures.

## The as-of instant

A read's instant is the one it is given, else that of the innermost `combupy.as_of` block around
it, else now:

```python
import combupy
from grid.models import Region

Region.objects.as_of("2019-01-01")  # the regions existing at the start of 1 January 2019
with combupy.as_of("2019-01-01"):
    Region.objects.all()  # the same
Region.objects.all()  # the regions existing now
```

An instant may be a `datetime`, a `date`, or a string with an ISO date or timestamp. A date, or a
timestamp without a time zone, is local to `TIME_ZONE`: `"2019-01-01"` is the start of that day
there.

Reads need no setup: the first one loads the project's settings and models, finding the project
from the current folder as the `combupy` command does, and connects to the database. Calling
`combupy.setup()` first does the same at once, as `django.setup()` does, so that broken settings or
a mistake in the catalog stop a program before it reads anything.

## Entities

`<EntityType>.objects` reads the entities of an entity type, its subtypes' included, that exist at
the instant, ordered by key. Each is an instance of its own type's class, with its `id`, `key`,
`name` and `lifetime`, and its attributes as they stand at the instant:

```pycon
>>> plant = PowerPlant.objects.as_of("2022-01-01").get(key="cl.plant.chillan_solar")
>>> plant.capacity_mw
Decimal('9')
```

An attribute with no version in force is `None`. A `Code` attribute reads as its code, and a
`Reference` attribute as the key of the entity it names.

Where only an entity type's code is at hand, as in a route of the HTTP API,
`combupy.query.entities(code)` gives the same reads as its class's `objects`, such as
`entities("power_plant").as_of("2022-01-01")`, and raises `LookupError` for a code the catalog
doesn't have. `combupy.query.entity(id, instant)` reads one entity by its numeric id, whatever its
type, and raises `DoesNotExist` for an id that names no entity, or one that doesn't exist at the
instant. A queryset sliced, such as `PowerPlant.objects.order_by("id")[:100]`, reads only those
entities.

### Filtering and ordering

Querysets filter, order and fetch as Django's do, lazily: nothing is read until a queryset is
iterated or `get` runs.

- `filter(**lookups)` keeps the entities that match every lookup. A lookup is `<name>=value` or
  `<name>__<lookup>=value`, where the name is `id`, `key`, `name` or an attribute of the type or of
  a type above it, and the lookup is `exact`, `lt`, `lte`, `gt`, `gte`, `in` (a collection of
  values) or `isnull` (a boolean). Values are read as the attribute's type reads them, so
  `capacity_mw__gte="100"` compares numbers.
- `order_by(*names)` orders by those names, `-<name>` for descending. Entities without a value come
  last, and the key orders what the names leave tied.
- `get(**lookups)` returns the one entity that matches, or raises `<EntityType>.DoesNotExist` or
  `<EntityType>.MultipleEntitiesReturned`.

```python
PowerPlant.objects.as_of("2022-01-01").filter(technology="solar", capacity_mw__gte=5)
PowerPlant.objects.filter(technology__in=["solar", "wind"]).order_by("-capacity_mw", "name")
```

A name the type doesn't have, an unknown lookup, or a value of the wrong type raises
`combupy.query.QueryError`.

### Which dataset readers see

When several datasets state versions of the same attributes in force at the instant, readers see
the version of the dataset with the lowest priority number; ties go to the dataset key that sorts
first. A reader gets that dataset's whole version, never values mixed from several datasets.

Each entity type of an entity's lineage that declares attributes has its own versions, resolved on
their own. An entity of a subtype may read its parent type's attributes from one dataset and its
own from another, when each is the best that states them.

### Every dataset's versions

An entity read from the registry also gives what every dataset states about it, whether readers see
it or not, so that disagreements between datasets stay visible:

- `entity.claims()` gives each dataset's claim of it, with its dataset, the winning claim first;
- `entity.attribute_versions()` gives each dataset's versions of its attributes, with their
  datasets: entity type by entity type, the root type first, then by start, then in the order
  datasets win.

`combupy.entity_facts.entity_facts(entity, instant)` gives an entity, by its key or its numeric
id, with its claims and every dataset's attribute versions, edges and aliases, each marked with
whether readers see it at the instant. It is what `combupy show` prints.

## Hierarchies

`<Hierarchy>.objects` reads a hierarchy, as of the instant its `as_of` gives, or that of
`combupy.as_of`, or now. `combupy.hierarchies.hierarchy(code)` gives the same reads from the
hierarchy's code, such as `hierarchy("geo_admin")`, and raises `LookupError` for a code the catalog
doesn't have. The reads take an entity, its key or its numeric id, and raise `LookupError` for a
key or an id that names no entity:

- `edges()` gives each child's edge in force, as `ResolvedEdge(child, parent, dataset)`, with
  `parent` None for a root;
- `tree(start=None)` gives the tree from its roots, or from the entity `start` down, as
  `TreeNode(entity, parent, depth, path)`: each node before its children, siblings in the order of
  their keys;
- `descendants(entity)` gives the nodes under the entity, each with its depth below it;
- `ancestors(entity)` gives the entities above it, nearest first, as `Ancestor(entity, depth)`:
  the parent at depth 1, the grandparent at depth 2, and so on, up to depth 100;
- `ancestor(entity, entity_type)` gives the nearest ancestor of that type (a class or a code) or
  a subtype of it, whatever its depth, or None; `nearest_ancestor(entity, entity_type)` gives the
  same as an `Ancestor`, with its depth.

```python
with combupy.as_of("2019-01-01"):
    GeoAdmin.objects.ancestor("cl.plant.chillan_solar", Region)  # the Ñuble region
    GeoAdmin.objects.descendants("cl.region.nuble")  # Chillán, then its plant
```

Ask for an ancestor by its type, never by its depth: inserting a level in the hierarchy changes
depths, but not the answer (see {doc}`/howto/insert-a-level`).

Each child's edge at the instant comes from the dataset that ranks first among those with an edge
of the child in force then, by the same priority as attributes. A winning edge with no parent makes
the child a root, even where another dataset gives it a parent. An entity with no edge at the
instant, and none under it, is not in the hierarchy then.

## Aliases

`by_alias(scheme, code)` finds the entity that another system's code meant at the instant, or None:

```python
Commune.objects.as_of("2017-01-01").by_alias("cl.cut", "08401")  # Chillán
Commune.objects.by_alias("cl.cut", "16101")  # Chillán too, now
```

A code means one entity at a time, across all datasets, so there is no priority to resolve. A
code may pass from one entity to another over time, even to an entity of another type:
`combupy.query.by_alias(scheme, code, instant)` finds the entity whatever its type, and raises
`LookupError` for a scheme that no alias has, at any time.

## Relations

Relations have no automatic priority. `<Relation>.objects.as_of(instant)`, or `.all()`, gives every
dataset's version in force at the instant, each as an instance of the relation's class: its entity
columns hold the entities' keys, its other columns their values, and `dataset` and `period` its
dataset and validity period. Versions come ordered by their entities' keys, then in the order
datasets win, and you choose between them.

```python
for ownership in Ownership.objects.as_of("2022-01-01"):
    print(ownership.owner, ownership.plant, ownership.share, ownership.dataset.key)
```

`combupy.relations.relation(code)` gives the same reads from the relation's code, and a read's
`naming(id)` keeps the versions that name an entity, by its numeric id, in any of their entity
columns.
