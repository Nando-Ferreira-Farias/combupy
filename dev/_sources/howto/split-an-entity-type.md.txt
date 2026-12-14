---
description: How to split an entity type into subtypes - declare and migrate them, claim the existing entities with their subtypes so that their keys and ids stay, then make the parent type abstract.
---

# How to split an entity type into subtypes

A catalog often starts with one entity type for things that later need telling apart: power plants
that turn out to need attributes of their own by technology. Splitting the type into subtypes keeps
every entity: its key, its id, and every fact about it, hierarchy edges and references included.
The parent type keeps the attributes the subtypes share, so their versions stay where they are.

A subtype counts as its parent type everywhere, so a dataset may narrow an entity to a subtype of
its type by claiming it with the subtype. The change goes through a sync, as every change of the
registry does, and the rules check every fact about the entity against its new type.

This guide splits the {doc}`tutorial </tutorial/index>`'s `PowerPlant` into `SolarPlant` and
`HydroPlant`.

## Declare the subtypes

Subclass the entity type, and give each subtype its code, its name and its own attributes:

```{code-block} python
:caption: `grid/models/__init__.py`
:emphasize-lines: 40-54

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

The hierarchy rule that puts a power plant under a commune holds for solar and hydro plants, and a
`Reference(PowerPlant)` accepts them. Write the migration, which creates the subtypes and a table
for the attributes of `SolarPlant`, and apply it:

```console
$ combupy makemigrations -m "Power plant subtypes"
Wrote migrations/..._power_plant_subtypes.py
$ combupy migrate
Applied ...: Power plant subtypes
```

## Claim the plants with their subtypes

A dataset claims an entity in the file of the type it gives it, so move the plants' rows from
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

Check the folder, then apply it:

```console
$ combupy validate
data/cl.curated: 17 facts, 0 errors, 0 warnings
data: 1 ticker, 0 errors, 0 warnings
$ combupy apply --execute
cl.curated: 3 inserts, 2 deletes
  claims:
    - cl.plant.antuco_hydro  Antuco Hydro (power_plant)  [1981-01-01, ∞)
    - cl.plant.chillan_solar  Chillán Solar (power_plant)  [2016-04-01, ∞)
    + cl.plant.antuco_hydro  Antuco Hydro (hydro_plant)  [1981-01-01, ∞)
    + cl.plant.chillan_solar  Chillán Solar (solar_plant)  [2016-04-01, ∞)
  attributes:
    + cl.plant.chillan_solar  solar_plant: tracking=true  [2021-01-01, ∞)
tickers: nothing to change

The plan is carried out.
```

A claim's entity type is one of its values, so the plan replaces each plant's claim with one that
gives the plant its subtype. The plants themselves stay, with their keys, their ids, their
`power_plant` versions and their edges: only their type narrows.

An entity's type is the most specific type its claims give it. Another dataset may still claim a
plant as a power plant, as a subtype counts as its parent type, but not as another subtype: a key
never means two kinds of thing.

## Make the parent type abstract

Once every power plant is a solar or a hydro plant, you can make `PowerPlant` abstract, so that
no entity is a plain power plant again:

```{code-block} python
:caption: `grid/models/__init__.py`
:emphasize-lines: 38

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

```console
$ combupy makemigrations -m "Power plants are abstract"
Wrote migrations/..._power_plants_are_abstract.py
$ combupy migrate
Applied ...: Power plants are abstract
$ combupy makemigrations --check
No changes detected.
```

From then on, a dataset folder claims power plants only in the files of the subtypes.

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
