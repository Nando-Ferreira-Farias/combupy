---
description: Part 2 of the tutorial - declare entity types, attributes, a code table and a hierarchy as Python classes, then create their tables with `makemigrations` and `migrate`.
---

# Part 2: Declaring the catalog

The catalog is what the registry can hold: its entity types, their attributes, the code tables
those take values from, the hierarchies entities form, and the relations between them. You declare
it as Python classes, as you declare models in Django.

## Writing the models

Open `grid/models/__init__.py` and declare the catalog:

```{code-block} python
:caption: `grid/models/__init__.py`
:emphasize-lines: 3-50

"""The catalog of grid: its entity types, attributes, relations, code tables,
hierarchies and hierarchy rules, declared as classes."""

from combupy import models


class Region(models.EntityType):
    class Meta:
        code = "region"
        name = "Region"


class Commune(models.EntityType):
    class Meta:
        code = "commune"
        name = "Commune"


class Technology(models.CodeTable):
    """How power plants generate electricity."""

    class Meta:
        code = "technology"
        codes = [
            ("solar", "Solar PV"),
            ("wind", "Wind"),
            ("hydro", "Hydro"),
        ]


class PowerPlant(models.EntityType):
    capacity_mw = models.Numeric()
    technology = models.Code(Technology)

    class Meta:
        code = "power_plant"
        name = "Power plant"


class GeoAdmin(models.Hierarchy):
    """Chile's administrative divisions, and the power plants in each commune."""

    class Meta:
        code = "geo_admin"
        name = "Administrative divisions"
        rules = [
            (None, Region),
            (Region, Commune),
            (Commune, PowerPlant),
        ]
```

Each class declares part of the catalog:

- An **entity type**, such as `Region`, is a kind of entity. Its `Meta` gives its `code`, which
  names it in data files and in the database, and its `name`. An entity of the type has a
  permanent key, such as `cl.region.nuble`, a name, and a lifetime: the period during which it
  exists.
- An **attribute**, such as `PowerPlant.capacity_mw`, is a typed fact about the entities of one
  type. Each dataset states versions of it, each with a validity period, so the registry keeps
  its history.
- A **code table**, such as `Technology`, is a fixed list of codes, and a `Code` attribute takes
  its values from one.
- A **hierarchy**, such as `GeoAdmin`, is a tree of entities that changes over time. Its rules
  list the (parent type, child type) pairs it allows: a region is a root (`None` as its parent
  type), a commune sits under a region, and a power plant under a commune.

The {doc}`registry topic guide </topics/registry>` describes every kind of declaration, relations
and subtypes included.

## Migrating the database

`makemigrations` compares the catalog with the migrations, and writes a migration for what has
changed: here, everything.

```console
$ combupy makemigrations -m "First catalog"
Wrote migrations/..._first_catalog.py
```

The migration's file name starts with its revision, a random identifier. The migration creates a
table for each code table and for each entity type that declares attributes, and inserts the
catalog's rows: its entity types, hierarchies, hierarchy rules and codes. Read it, as you would a
Django migration, then apply it:

```console
$ combupy migrate
Applied combupy_0001: the registry's core tables
Applied ...: First catalog
```

`migrate` applies combupy's own core migrations first, then the project's. The database now holds
the registry's schema, which `makemigrations --check` confirms matches the catalog. Run it in your
continuous integration, to catch a forgotten migration: it exits with 1 when the catalog has
changes that no migration holds.

```console
$ combupy makemigrations --check
No changes detected.
```

The registry is empty. In {doc}`the next part <dataset>`, you fill it with a dataset.
