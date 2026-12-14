---
description: How to correct what a source dataset states, with a curated dataset of a higher priority, so that readers see the correction while the source's data stays as it is.
---

# How to correct a source with a curated dataset

A source dataset, loaded from another system, sometimes states something wrong: a typo in a
capacity, an outdated name. Rather than edit the source's data, which its next load would undo,
state the correction in a curated dataset of a higher priority. Readers see the dataset with the
lowest priority number, so they see the correction, and the source's data stays as the source gives
it.

This guide starts from the project that the {doc}`tutorial </tutorial/index>` builds, whose
dataset `cl.curated` has the default priority, 0.

## Load the source

Here the source is the grid operator's list of power plants, `cen.plants`, with priority 100, so
that `cl.curated` ranks above it. A loader would usually write it; here it is a folder. It names
Chillán Solar its own way, and it gives Antuco Wind a capacity of 1500 MW, where the plant has 150:

```{code-block} text
:caption: `data/cen.plants/_dataset.tsv`

field	value
key	cen.plants
kind	source
priority	100
description	Power plants, as the grid operator lists them.
```

```{code-block} text
:caption: `data/cen.plants/entity/power_plant.tsv`

key	name	exists_from	exists_to
cl.plant.antuco_wind	Antuco Wind	2020-05-01	
cl.plant.chillan_solar	PFV Chillán	2016-04-01	
```

```{code-block} text
:caption: `data/cen.plants/attribute/power_plant.tsv`

key	valid_from	valid_to	capacity_mw	technology
cl.plant.antuco_wind	2020-05-01		1500	wind
cl.plant.chillan_solar	2016-04-01		9	solar
```

```{code-block} text
:caption: `data/cen.plants/hierarchy/geo_admin.tsv`

child	parent	valid_from	valid_to
cl.plant.antuco_wind	cl.commune.antuco	2020-05-01	
cl.plant.chillan_solar	cl.commune.chillan	2016-04-01	
```

The source places its plants in communes that only `cl.curated` claims. `validate` checks each
folder on its own, so it warns about those keys, which another dataset must claim:

```console
$ combupy validate data/cen.plants
data/cen.plants: warning: cl.commune.antuco: cen.plants references it but doesn't claim it, so another dataset must claim it
data/cen.plants: warning: cl.commune.chillan: cen.plants references it but doesn't claim it, so another dataset must claim it
data/cen.plants: 6 facts, 0 errors, 2 warnings
```

Apply every dataset folder:

```console
$ combupy apply --execute
cen.plants: 6 inserts
  claims:
    + cl.plant.antuco_wind  Antuco Wind (power_plant)  [2020-05-01, ∞)
    + cl.plant.chillan_solar  PFV Chillán (power_plant)  [2016-04-01, ∞)
  attributes:
    + cl.plant.antuco_wind  power_plant: capacity_mw=1500 technology=wind  [2020-05-01, ∞)
    + cl.plant.chillan_solar  power_plant: capacity_mw=9 technology=solar  [2016-04-01, ∞)
  edges:
    + cl.plant.antuco_wind  geo_admin: under cl.commune.antuco  [2020-05-01, ∞)
    + cl.plant.chillan_solar  geo_admin: under cl.commune.chillan  [2016-04-01, ∞)
  creates cl.plant.antuco_wind
cl.curated: nothing to change
tickers: nothing to change

The plan is carried out.
```

Where the two datasets disagree, readers already see `cl.curated`: Chillán Solar keeps its name,
and its capacity before 2021. Antuco Wind, which only the source states, reads 1500 MW:

```console
$ combupy show cl.plant.antuco_wind --as-of 2024-01-01
cl.plant.antuco_wind: Antuco Wind (power_plant), lifetime [2020-05-01, ∞)
As of 2024-01-01, readers see the versions marked *.

claims:
  * [2020-05-01, ∞)  Antuco Wind  [cen.plants, priority 100]

attributes:
  * [2020-05-01, ∞)  power_plant: capacity_mw=1500 technology=wind  [cen.plants, priority 100]

edges:
  * [2020-05-01, ∞)  geo_admin: under cl.commune.antuco  [cen.plants, priority 100]

aliases: none
```

## State the correction

Add the right version to the curated dataset. A reader gets one dataset's whole version of an
entity type's attributes, never values mixed from several datasets, so the correction gives every
attribute of the version, the technology as well as the capacity, over the same validity period:

```{code-block} text
:caption: `data/cl.curated/attribute/power_plant.tsv`
:emphasize-lines: 5

key	valid_from	valid_to	capacity_mw	technology
cl.plant.antuco_hydro	1981-01-01		320	hydro
cl.plant.chillan_solar	2016-04-01	2021-01-01	3	solar
cl.plant.chillan_solar	2021-01-01		9	solar
cl.plant.antuco_wind	2020-05-01		150	wind
```

The curated dataset doesn't claim the plant: the correction is about an entity that the source
claims, and lies within the lifetime the source gives it. `validate` warns about the key, and
`apply` checks the version against the source's claim:

```console
$ combupy validate data/cl.curated
data/cl.curated: warning: cl.plant.antuco_wind: cl.curated references it but doesn't claim it, so another dataset must claim it
data/cl.curated: 17 facts, 0 errors, 1 warning
$ combupy apply --execute
cen.plants: nothing to change
cl.curated: 1 insert
  attributes:
    + cl.plant.antuco_wind  power_plant: capacity_mw=150 technology=wind  [2020-05-01, ∞)
tickers: nothing to change

The plan is carried out.
```

## Check what readers see

`show` lists both versions, and marks the curated one as the one readers see:

```console
$ combupy show cl.plant.antuco_wind --as-of 2024-01-01
cl.plant.antuco_wind: Antuco Wind (power_plant), lifetime [2020-05-01, ∞)
As of 2024-01-01, readers see the versions marked *.

claims:
  * [2020-05-01, ∞)  Antuco Wind  [cen.plants, priority 100]

attributes:
  * [2020-05-01, ∞)  power_plant: capacity_mw=150 technology=wind  [cl.curated, priority 0]
    [2020-05-01, ∞)  power_plant: capacity_mw=1500 technology=wind  [cen.plants, priority 100]

edges:
  * [2020-05-01, ∞)  geo_admin: under cl.commune.antuco  [cen.plants, priority 100]

aliases: none
```

Reads from Python see the correction, and every dataset's versions stay readable:

```pycon
>>> from grid.models import PowerPlant
>>> wind = PowerPlant.objects.as_of("2024-01-01").get(key="cl.plant.antuco_wind")
>>> wind.capacity_mw
Decimal('150')
>>> [(dataset.key, version.attributes["capacity_mw"]) for dataset, version in wind.attribute_versions()]
[('cl.curated', Decimal('150')), ('cen.plants', Decimal('1500'))]
```

A name is corrected the same way: a curated claim of the key, with the right name, outranks the
source's claim. That is why Chillán Solar keeps the name that `cl.curated` gives it:

```pycon
>>> solar = PowerPlant.objects.as_of("2024-01-01").get(key="cl.plant.chillan_solar")
>>> [(dataset.key, claim.name) for dataset, claim in solar.claims()]
[('cl.curated', 'Chillán Solar'), ('cen.plants', 'PFV Chillán')]
>>> solar.name
'Chillán Solar'
```

When the source fixes its data, remove the correction from the curated dataset and apply it again:
readers then see the source's own version.
