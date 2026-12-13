---
description: Part 4 of the tutorial - read the registry as of an instant, with `combupy show` and from Python, through entity types, hierarchies and `combupy.as_of`.
---

# Part 4: Reading the registry

Every read of the registry looks at one instant, its as-of instant, and sees the facts in force
then.

## Showing an entity

`show` lists what every dataset states about an entity, and marks with `*` what readers see at the
instant. On 1 January 2018, Chillán was still in the Biobío region:

```console
$ combupy show cl.commune.chillan --as-of 2018-01-01
cl.commune.chillan: Chillán (commune), lifetime [-∞, ∞)
As of 2018-01-01, readers see the versions marked *.

claims:
  * [-∞, ∞)  Chillán  [cl.curated, priority 0]

attributes: none

edges:
  * [-∞, 2018-09-06)  geo_admin: under cl.region.biobio  [cl.curated, priority 0]
    [2018-09-06, ∞)  geo_admin: under cl.region.nuble  [cl.curated, priority 0]

aliases: none
```

With `--json`, `show` prints the same as JSON, as `apply` does its plan.

## Reading from Python

Start Python in the project's root, the folder `grid`, with `python`. combupy reads the project's
settings and connects to its database on the first read.

An entity type's `objects` reads its entities. `as_of` gives the instant, as a date, an ISO
timestamp or a `datetime`, and a plain date is the start of that day in `TIME_ZONE`:

```pycon
>>> from grid.models import Commune, GeoAdmin, PowerPlant, Region
>>> list(Region.objects.as_of("2018-01-01"))
[<Region cl.region.biobio>]
>>> list(Region.objects.as_of("2019-01-01"))
[<Region cl.region.biobio>, <Region cl.region.nuble>]
```

Each entity comes with the attributes in force at the instant. `get` finds one entity, and
`filter` and `order_by` select and sort, as in Django:

```pycon
>>> plant = PowerPlant.objects.as_of("2019-01-01").get(key="cl.plant.chillan_solar")
>>> plant.name, plant.capacity_mw, plant.technology
('Chillán Solar', Decimal('3'), 'solar')
>>> PowerPlant.objects.as_of("2022-01-01").get(key="cl.plant.chillan_solar").capacity_mw
Decimal('9')
>>> list(PowerPlant.objects.as_of("2022-01-01").filter(capacity_mw__lt=100))
[<PowerPlant cl.plant.chillan_solar>]
>>> list(PowerPlant.objects.as_of("2022-01-01").order_by("-capacity_mw"))
[<PowerPlant cl.plant.antuco_hydro>, <PowerPlant cl.plant.chillan_solar>]
```

A hierarchy's `objects` reads its edges and trees. Ask for an entity's ancestor by its type: the
region of Chillán Solar changes on 6 September 2018, though the plant never moved:

```pycon
>>> GeoAdmin.objects.as_of("2018-01-01").ancestor("cl.plant.chillan_solar", Region)
<Region cl.region.biobio>
>>> GeoAdmin.objects.as_of("2019-01-01").ancestor("cl.plant.chillan_solar", Region)
<Region cl.region.nuble>
```

`combupy.as_of` sets the instant of every read inside it that doesn't give one, so that a whole
analysis runs as of the same instant:

```pycon
>>> import combupy
>>> with combupy.as_of("2019-01-01"):
...     for node in GeoAdmin.objects.tree():
...         print("  " * node.depth + node.entity.name)
Biobío
  Antuco
    Antuco Hydro
Ñuble
  Chillán
    Chillán Solar
```

An entity also gives every dataset's versions of its attributes, whether readers see them or not:

```pycon
>>> for dataset, version in plant.attribute_versions():
...     print(dataset.key, version.attributes, version.period)
cl.curated {'capacity_mw': Decimal('3'), 'technology': 'solar'} [2016-04-01T03:00:00+00:00, 2021-01-01T03:00:00+00:00)
cl.curated {'capacity_mw': Decimal('9'), 'technology': 'solar'} [2021-01-01T03:00:00+00:00, ∞)
```

Instants are kept in UTC: the start of 1 April 2016 in Santiago is 03:00 UTC.

## What's next

You have been through the whole loop: a catalog, its migrations, a dataset, its plan, and reads as
of an instant. From here:

- the {doc}`topic guides </topics/index>` explain each part in depth: how several datasets share
  an entity and which one readers see, how a sync plans its changes, and every file of the data
  contract;
- the {doc}`how-to guides </howto/index>` change this project: correcting a source with a
  curated dataset, splitting an entity type into subtypes, and inserting a level in a hierarchy;
- the {doc}`reference </reference/index>` describes every command, setting and class.
