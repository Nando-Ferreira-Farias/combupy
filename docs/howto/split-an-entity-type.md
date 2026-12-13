---
description: How to split an entity type into subtypes - declare them, re-type the existing entities in a migration so that their keys and ids stay, and move their claims in the data.
---

# How to split an entity type into subtypes

A catalog often starts with one entity type for things that later need telling apart: power plants
that turn out to need attributes of their own by technology. Splitting the type into subtypes keeps
every entity: its key, its id, and every fact about it, hierarchy edges and references included.
The parent type keeps the attributes the subtypes share, so their versions stay where they are.

This guide splits the {doc}`tutorial </tutorial/index>`'s `PowerPlant` into `SolarPlant` and
`HydroPlant`.

## Declare the subtypes

Subclass the entity type, and give each subtype its code, its name and its own attributes. Make
the parent type abstract when every entity should have one of the subtypes:

```{code-block} python
:caption: `grid/models/__init__.py`
:emphasize-lines: 38-53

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
        abstract = True


class SolarPlant(PowerPlant):
    tracking = models.Boolean(null=True)
    """Whether its panels track the sun."""

    class Meta:
        code = "solar_plant"
        name = "Solar plant"


class HydroPlant(PowerPlant):
    class Meta:
        code = "hydro_plant"
        name = "Hydro plant"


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

A subtype counts as its parent type everywhere: the hierarchy rule that puts a power plant under a
commune holds for solar and hydro plants, and a `Reference(PowerPlant)` accepts them.

## Write the migration

```console
$ combupy makemigrations -m "Split power plants"
Wrote migrations/..._split_power_plants.py
```

The migration creates the subtypes, a table for the attributes of `SolarPlant`, and makes
`PowerPlant` abstract. The entities are still power plants, though, and an entity's type is part of
its identity: a dataset that claims an existing key with another type is refused. So the migration
must also give each entity its subtype. Open it, and add the re-typing at the end of `upgrade()`.
Migrations never name the registry's schema, so the tables go unqualified:

```{code-block} python
:caption: At the end of `upgrade()` in `migrations/*_split_power_plants.py`

    # Give each power plant its subtype. Its key, its id and its facts stay as they are.
    op.execute(
        "UPDATE entity SET type_id = (SELECT id FROM entity_type WHERE code = 'solar_plant')"
        " WHERE key IN ('cl.plant.chillan_solar')"
    )
    op.execute(
        "UPDATE entity SET type_id = (SELECT id FROM entity_type WHERE code = 'hydro_plant')"
        " WHERE key IN ('cl.plant.antuco_hydro')"
    )
```

Any query that selects the entities will do: one with many plants might select them by their
`technology`, from the `power_plant` attribute table. The re-typing runs wherever the migration
does, so every database of the project, a colleague's or production, gets the same subtypes.

`downgrade()` must give the entities their old type back before it drops the subtypes:

```{code-block} python
:caption: At the start of `downgrade()` in `migrations/*_split_power_plants.py`

    op.execute(
        "UPDATE entity SET type_id = (SELECT id FROM entity_type WHERE code = 'power_plant')"
        " WHERE type_id IN"
        " (SELECT id FROM entity_type WHERE code IN ('solar_plant', 'hydro_plant'))"
    )
```

Apply it, and check that the migrations hold the whole catalog:

```console
$ combupy migrate
Applied ...: Split power plants
$ combupy makemigrations --check
No changes detected.
```

## Move the claims in the data

A dataset claims an entity in the file of its own type, so move the plants' rows from
`entity/power_plant.tsv` to the files of their subtypes. Their keys don't change:

```console
$ rm data/cl.curated/entity/power_plant.tsv
```

```{code-block} text
:caption: `data/cl.curated/entity/solar_plant.tsv`

key	name	exists_from	exists_to
cl.plant.chillan_solar	Chillán Solar	2016-04-01	
```

```{code-block} text
:caption: `data/cl.curated/entity/hydro_plant.tsv`

key	name	exists_from	exists_to
cl.plant.antuco_hydro	Antuco Hydro	1981-01-01	
```

The shared attributes stay in `attribute/power_plant.tsv`, as their versions stay in the
`power_plant` table. A subtype's own attributes go in its own file, here Chillán Solar's trackers,
installed with its 2021 upgrade:

```{code-block} text
:caption: `data/cl.curated/attribute/solar_plant.tsv`

key	valid_from	valid_to	tracking
cl.plant.chillan_solar	2021-01-01		true
```

The plan holds only that new version: the claims already match the registry, where the migration
re-typed the plants.

```console
$ combupy validate
data/cl.curated: 17 facts, 0 errors, 0 warnings
$ combupy apply --execute
cl.curated: 1 insert
  attributes:
    + cl.plant.chillan_solar  solar_plant: tracking=true  [2021-01-01, ∞)

The plan is carried out.
```

Every other dataset that claims the plants must claim them with their subtypes too, from its next
sync on: a loader produces the subtypes from then on.

## Read the subtypes

A read of the parent type gives every plant, each as an instance of its subtype, and a read of a
subtype gives its own entities, with the attributes of both types:

```pycon
>>> from grid.models import HydroPlant, PowerPlant, SolarPlant
>>> list(PowerPlant.objects.as_of("2022-01-01"))
[<HydroPlant cl.plant.antuco_hydro>, <SolarPlant cl.plant.chillan_solar>]
>>> solar = SolarPlant.objects.as_of("2022-01-01").get(key="cl.plant.chillan_solar")
>>> solar.capacity_mw, solar.technology, solar.tracking
(Decimal('9'), 'solar', True)
>>> list(HydroPlant.objects.as_of("2022-01-01"))
[<HydroPlant cl.plant.antuco_hydro>]
```
