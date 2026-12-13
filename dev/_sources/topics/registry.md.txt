---
description: The registry's concepts - entities and keys, entity types, attributes, code tables, relations, hierarchies and aliases - and how a project declares its catalog and migrates it.
---

# The registry and its catalog

combupy keeps a registry of real-world entities, such as regions, communes and power plants, and of
the facts datasets state about them over time. This guide describes what the registry holds and how
a project declares it. {doc}`sync` describes how datasets change it, and {doc}`reads` how to read it.

## Entities and keys

An **entity** is a real-world thing tracked over time. Its **key**, such as `cl.commune.chillan`,
is permanent and unique in the registry: datasets name entities by their keys, and two datasets
that name the same key describe the same entity. An entity also has an id, which never changes
either, and is what the database's tables point to.

Each entity has an **entity type**, a **name** and a **lifetime**: the period during which it
exists. Its name and lifetime come from the datasets that claim it (see {doc}`sync`).

## The catalog

The **catalog** is a project's declared structure: its entity types, attributes, relations, code
tables, hierarchies and hierarchy rules. A project declares it as Python classes in the modules its
`MODELS` setting lists, as a Django project declares its models. A class belongs to the catalog
when one of those modules, or a submodule of one that is imported, defines it at its top level.

combupy reads the catalog when the models load, before any command that needs them runs, and checks
it as a whole: a missing or duplicate code, an attribute name combupy uses itself, a rule naming an
entity type that isn't in the catalog. It reports every mistake at once, as a
`combupy.catalog.CatalogError`, and the command exits with 2.

### Entity types

An entity type is a subclass of `models.EntityType`, whose `Meta` gives its `code`, which names it
in data files, in the database and in messages, and its `name`:

```python
from combupy import models


class Facility(models.EntityType):
    class Meta:
        code = "facility"
        name = "Facility"
        abstract = True


class PowerPlant(Facility):
    class Meta:
        code = "power_plant"
        name = "Power plant"
```

Subclassing an entity type makes it the **parent type**: entity types form a tree, and an entity
of a subtype counts as an entity of its parent type everywhere, in hierarchy rules, references
and reads. An **abstract type** (`abstract = True`) only groups subtypes: no entity has it as its
own type.

An entity's type is the most specific type its claims give it, and a key never means two kinds of
thing: a claim may narrow an entity to a subtype of its type, but not give it a type off its
lineage. {doc}`/howto/split-an-entity-type` shows how to move entities to new subtypes.

### Attributes

An **attribute** is a typed fact about the entities of one entity type, declared in its class
body. Each dataset states **versions** of an entity's attributes, each holding for a validity
period, so the registry keeps their history. Attributes suit values that rarely change, such as a
plant's capacity.

```python
class PowerPlant(Facility):
    capacity_mw = models.Numeric()
    commissioned = models.Date(null=True)
    technology = models.Code(Technology)
    backs_up = models.Reference(Facility, null=True)
```

| Attribute | Python value | A data file's cell |
| --- | --- | --- |
| `Text` | `str` | the text |
| `Integer` | `int` | a whole number |
| `Numeric` | `decimal.Decimal` | a number |
| `Float` | `float` | a number |
| `Boolean` | `bool` | `true` or `false`, in any case |
| `Date` | `datetime.date` | `YYYY-MM-DD` |
| `Timestamp` | `datetime.datetime`, in UTC | an ISO timestamp, or a date: the start of that day in the dataset's time zone |
| `Code(table)` | the code, a `str` | the code |
| `Reference(entity_type)` | the entity's key, a `str` | the entity's key |

A version must give every attribute unless it is declared with `null=True`. A `Code` attribute
takes its values from a code table, and a `Reference` attribute names another entity, of the given
entity type or a subtype of it: a reference to an entity of another type is refused. Code tables
and entity types may be given as their classes or their codes.

A subtype's attributes add to those of its parent type: a power plant has a facility's attributes
and its own. Each entity type that declares attributes gets a table of its own, named after its
code, which holds only the attributes it declares. A version holds the attributes of one entity
type, so an entity has a version for each type of its lineage that declares attributes, and readers
resolve each of them on its own (see {doc}`reads`).

### Code tables

A **code table** is a fixed reference list of codes, each with a name, such as generation
technologies. It is a subclass of `models.CodeTable`, whose `Meta` lists its codes as (code, name)
pairs, or as a mapping of names by code:

```python
class Technology(models.CodeTable):
    class Meta:
        code = "technology"
        codes = [("solar", "Solar PV"), ("wind", "Wind"), ("hydro", "Hydro")]
```

The codes are part of the catalog: migrations insert, rename and remove them.

### Relations

A **relation** is a typed, time-bound link between several entities that a hierarchy can't hold,
such as a line's two ends or an ownership share. It is a subclass of `models.Relation`. Its
`Reference` columns are its entity columns, each with a required entity type, and its other columns
are typed like attributes:

```python
class Ownership(models.Relation):
    owner = models.Reference(Company)
    plant = models.Reference(PowerPlant)
    share = models.Numeric()

    class Meta:
        code = "ownership"
```

The entity columns identify a version: one dataset's versions of a relation between the same
entities never overlap. Relations have no priority: readers get every dataset's versions, each with
its dataset, and choose between them.

### Hierarchies and hierarchy rules

A **hierarchy** is a named tree of entities that changes over time, such as a country's
administrative divisions. It is a subclass of `models.Hierarchy`, whose `Meta` gives its `code`,
`name`, an optional `description`, and its **hierarchy rules**: the (parent type, child type) pairs
it allows, with `None` as the parent type of a root type:

```python
class GeoAdmin(models.Hierarchy):
    class Meta:
        code = "geo_admin"
        name = "Administrative divisions"
        rules = [(None, Region), (Region, Commune)]
```

A rule matches subtypes on both sides, so adding a subtype doesn't mean repeating every rule. A
subclass of `models.HierarchyRules` adds rules to a hierarchy that another module declares, so that
a later part of a catalog can hang its types under an existing tree:

```python
class PlantsInCommunes(models.HierarchyRules):
    class Meta:
        hierarchy = GeoAdmin
        rules = [(Commune, PowerPlant)]
```

Datasets state **edges**: during its validity period, a child sits under a parent, or is a root.
Every edge must follow the hierarchy's rules, a child has one parent at a time in each dataset, and
no combination of datasets' edges may form a cycle.

### Aliases

An **alias** is another system's code for an entity, such as `16101`, Chillán's code in the
`cl.cut` scheme of Chile's territorial codes. Aliases need no declaration: a dataset states them
in any scheme it names. A code means one entity at a time, across all datasets, so readers can
find the entity a code meant at any instant.

## Migrations

A project's database follows its catalog through migrations, as a Django project's does.
`combupy makemigrations` compares the catalog with what the migrations make of a database, and
writes a migration into the `migrations/` folder for every change: the tables, their constraints,
and the catalog's rows (entity types, hierarchies, hierarchy rules and codes). `combupy migrate`
applies combupy's own core migrations, then the project's, in one transaction.

`combupy migrate TARGET` moves the project's migrations to the migration `TARGET` instead, as
Django's `migrate` does: it applies the migrations up to it and unapplies those after it, running
their `downgrade()`. `TARGET` is the migration's revision, or the start of it, as the migration's
file name begins with it; `zero` unapplies every project migration. combupy's own core migrations
stay applied.

A migration is an [Alembic](https://alembic.sqlalchemy.org/) script. Review it before applying it,
and edit it when a change needs more than the catalog says. Migration files never name the
registry's schema: combupy
puts the schema first on PostgreSQL's search path while it migrates, so that the same files
migrate whichever schema `REGISTRY_SCHEMA` names.

Run `combupy makemigrations --check` in continuous integration: it exits with 1 when the catalog
has changes that no migration holds.

## In the database

The registry lives in one PostgreSQL schema, `registry` by default:

- the core tables, which combupy's own migrations create: `dataset`, `entity_type`, `entity`,
  `entity_claim`, `hierarchy`, `hierarchy_rule`, `hierarchy_edge` and `entity_alias`;
- a table for each entity type that declares attributes, named after its code;
- a table for each relation and each code table, named after its code.

Every validity period is a `tstzrange`, and never empty. Exclusion constraints keep one dataset's
versions of a fact from overlapping, even with writers running at once; every other rule is
checked in Python, on every write (see {doc}`sync`). combupy needs the `btree_gist` extension for
those constraints, and `migrate` creates it when it is missing.
