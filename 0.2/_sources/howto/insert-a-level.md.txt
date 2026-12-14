---
description: How to insert a level in a hierarchy - declare the new entity type and its rules, add its entities, and move the edges under them, without breaking reads that ask for ancestors by type.
---

# How to insert a level in a hierarchy

A hierarchy often gains a level: provinces between regions and communes, or feeders between
substations and generators. Inserting one changes the depth of everything below it, but no read
that asks for an ancestor by its type, as `ancestor(entity, Region)` does.

This guide inserts Chile's provinces between the regions and the communes of the
{doc}`tutorial </tutorial/index>`'s `geo_admin` hierarchy.

## Declare the level

Declare the new entity type, and change the hierarchy's rules: a province sits under a region, and
a commune under a province:

```{code-block} python
:caption: `grid/models/__init__.py`
:emphasize-lines: 11-16,54-55

"""The catalog of grid: its entity types, attributes, relations, code tables,
hierarchies and hierarchy rules, declared as classes."""

from combupy import models


class Region(models.EntityType):
    class Meta:
        code = "region"
        name = "Region"


class Province(models.EntityType):
    class Meta:
        code = "province"
        name = "Province"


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
            (Region, Province),
            (Province, Commune),
            (Commune, PowerPlant),
        ]
```

This drops the rule that put communes directly under regions, so every dataset's edges of
communes must move under provinces in the same `apply`, or the plan breaks the hierarchy's rules.
Keep the old rule if the level is optional, where some communes have no province, or while
datasets that you don't apply at once still place communes under regions; drop it in a later
migration once none does.

```console
$ combupy makemigrations -m "Add provinces"
Wrote migrations/..._add_provinces.py
$ combupy migrate
Applied ...: Add provinces
```

## Add the entities and move the edges

Claim the provinces. Ñuble was a province of the Biobío region until 6 September 2018, when the
new Ñuble region took its communes, and Chillán went to the new province of Diguillín:

```{code-block} text
:caption: `data/cl.curated/entity/province.tsv`

key	name	exists_from	exists_to
cl.province.biobio	Biobío		
cl.province.diguillin	Diguillín	2018-09-06	
cl.province.nuble	Ñuble		2018-09-06
```

Then place the provinces under their regions, and the communes under their provinces. The periods
of the new edges depend on why the level appears:

- **The model got more detail**: the provinces were always there, and the registry didn't record
  them. Replace the communes' edges over their whole periods, as here.
- **The world changed**: a new level appears at an instant. End the old edges then, and start new
  ones, as the 2018 change does.

```{code-block} text
:caption: `data/cl.curated/hierarchy/geo_admin.tsv`
:emphasize-lines: 4-9

child	parent	valid_from	valid_to
cl.region.biobio			
cl.region.nuble		2018-09-06	
cl.province.biobio	cl.region.biobio		
cl.province.nuble	cl.region.biobio		2018-09-06
cl.province.diguillin	cl.region.nuble	2018-09-06	
cl.commune.antuco	cl.province.biobio		
cl.commune.chillan	cl.province.nuble		2018-09-06
cl.commune.chillan	cl.province.diguillin	2018-09-06	
cl.plant.antuco_hydro	cl.commune.antuco	1981-01-01	
cl.plant.chillan_solar	cl.commune.chillan	2016-04-01	
```

Applying the folder replaces the communes' edges, deleting the old versions and inserting the new
ones, in one transaction:

```console
$ combupy validate
data/cl.curated: 22 facts, 0 errors, 0 warnings
data: 1 ticker, 0 errors, 0 warnings
$ combupy apply --execute
cl.curated: 9 inserts, 3 deletes
  claims:
    + cl.province.biobio  Biobío (province)  [-∞, ∞)
    + cl.province.diguillin  Diguillín (province)  [2018-09-06, ∞)
    + cl.province.nuble  Ñuble (province)  [-∞, 2018-09-06)
  edges:
    - cl.commune.antuco  geo_admin: under cl.region.biobio  [-∞, ∞)
    - cl.commune.chillan  geo_admin: under cl.region.nuble  [2018-09-06, ∞)
    - cl.commune.chillan  geo_admin: under cl.region.biobio  [-∞, 2018-09-06)
    + cl.province.biobio  geo_admin: under cl.region.biobio  [-∞, ∞)
    + cl.province.nuble  geo_admin: under cl.region.biobio  [-∞, 2018-09-06)
    + cl.province.diguillin  geo_admin: under cl.region.nuble  [2018-09-06, ∞)
    + cl.commune.antuco  geo_admin: under cl.province.biobio  [-∞, ∞)
    + cl.commune.chillan  geo_admin: under cl.province.nuble  [-∞, 2018-09-06)
    + cl.commune.chillan  geo_admin: under cl.province.diguillin  [2018-09-06, ∞)
  creates cl.province.biobio, cl.province.diguillin, cl.province.nuble
tickers: nothing to change

The plan is carried out.
```

## Check the reads

The plant's ancestors have moved one level up, but its region is the same:

```pycon
>>> from grid.models import GeoAdmin, Region
>>> hierarchy = GeoAdmin.objects.as_of("2019-01-01")
>>> [
...     (ancestor.entity.name, ancestor.depth)
...     for ancestor in hierarchy.ancestors("cl.plant.chillan_solar")
... ]
[('Chillán', 1), ('Diguillín', 2), ('Ñuble', 3)]
>>> hierarchy.ancestor("cl.plant.chillan_solar", Region)
<Region cl.region.nuble>
>>> GeoAdmin.objects.as_of("2018-01-01").ancestor("cl.plant.chillan_solar", Region)
<Region cl.region.biobio>
```

A read that asked for the grandparent, at depth 2, would now get a province instead of a region:
ask for ancestors by their type, never by their depth.
