---
description: Part 3 of the tutorial - write a curated dataset as a folder of TSV files, check it with `combupy validate`, and apply it with `combupy apply --execute`.
---

# Part 3: Applying a curated dataset

A dataset is a source of facts, such as a folder you curate by hand, a loader that reads another
system, or a derivation. Every fact in the registry comes from a dataset, and several datasets may
state facts about the same entity. Here you write a curated dataset as a folder of TSV files, the
data contract.

## Writing the dataset

A dataset folder lives in the data folder, `data/`. Its `_dataset.tsv` gives the dataset's key and
kind, here a dataset curated by hand:

```{code-block} text
:caption: `data/cl.curated/_dataset.tsv`

field	value
key	cl.curated
kind	curated
description	Chile's regions, communes and power plants, curated by hand.
```

Every file is UTF-8 text with a header line, and its cells are separated by tabs.

The files in `entity/` claim entities: they state that each key exists, of the file's entity type,
with a name and a lifetime from `exists_from` to `exists_to`. A plain date is the start of that
day in `TIME_ZONE`, and an empty cell is an open end. The Ñuble region exists from 6 September
2018:

```{code-block} text
:caption: `data/cl.curated/entity/region.tsv`

key	name	exists_from	exists_to
cl.region.biobio	Biobío		
cl.region.nuble	Ñuble	2018-09-06	
```

```{code-block} text
:caption: `data/cl.curated/entity/commune.tsv`

key	name	exists_from	exists_to
cl.commune.antuco	Antuco		
cl.commune.chillan	Chillán		
```

```{code-block} text
:caption: `data/cl.curated/entity/power_plant.tsv`

key	name	exists_from	exists_to
cl.plant.antuco_hydro	Antuco Hydro	1981-01-01	
cl.plant.chillan_solar	Chillán Solar	2016-04-01	
```

The files in `attribute/` state versions of the attributes, each with a validity period from
`valid_from` to `valid_to`. A `Code` attribute's column holds a code:

```{code-block} text
:caption: `data/cl.curated/attribute/power_plant.tsv`

key	valid_from	valid_to	capacity_mw	technology
cl.plant.antuco_hydro	1981-01-01		320	hydro
cl.plant.chillan_solar	2016-04-01		3	solar
```

The files in `hierarchy/` state edges: during its validity period, each child sits under its
parent, or is a root when it has none. Chillán has two edges, one for each region it belonged to:

```{code-block} text
:caption: `data/cl.curated/hierarchy/geo_admin.tsv`

child	parent	valid_from	valid_to
cl.region.biobio			
cl.region.nuble		2018-09-06	
cl.commune.antuco	cl.region.biobio		
cl.commune.chillan	cl.region.biobio		2018-09-06
cl.commune.chillan	cl.region.nuble	2018-09-06	
cl.plant.antuco_hydro	cl.commune.antuco	1981-01-01	
cl.plant.chillan_solar	cl.commune.chillan	2016-04-01	
```

The files follow from the catalog: an entity type's attribute file has a column for each of its
attributes, and adding one to the catalog adds its column. The
{doc}`data contract topic guide </topics/data-contract>` describes every file.

## Validating it

`validate` checks dataset folders offline, without the database: their files and values, and the
registry's rules among their facts, such as hierarchy rules, overlapping versions and facts outside
the lifetimes of their entities. With no folder, it checks every dataset folder in `data/`:

```console
$ combupy validate
data/cl.curated: 15 facts, 0 errors, 0 warnings
```

It lists each problem with its file, line and column, and exits with 1 if it finds any.

## Applying it

`apply` shows the plan that makes the registry match the dataset folders: the versions it would
insert, close and delete. It changes nothing:

```console
$ combupy apply
cl.curated: 15 inserts
  claims:
    + cl.commune.antuco  Antuco (commune)  [-∞, ∞)
    + cl.commune.chillan  Chillán (commune)  [-∞, ∞)
    + cl.plant.antuco_hydro  Antuco Hydro (power_plant)  [1981-01-01, ∞)
    + cl.plant.chillan_solar  Chillán Solar (power_plant)  [2016-04-01, ∞)
    + cl.region.biobio  Biobío (region)  [-∞, ∞)
    + cl.region.nuble  Ñuble (region)  [2018-09-06, ∞)
  attributes:
    + cl.plant.antuco_hydro  power_plant: capacity_mw=320 technology=hydro  [1981-01-01, ∞)
    + cl.plant.chillan_solar  power_plant: capacity_mw=3 technology=solar  [2016-04-01, ∞)
  edges:
    + cl.region.biobio  geo_admin: a root  [-∞, ∞)
    + cl.region.nuble  geo_admin: a root  [2018-09-06, ∞)
    + cl.commune.antuco  geo_admin: under cl.region.biobio  [-∞, ∞)
    + cl.commune.chillan  geo_admin: under cl.region.biobio  [-∞, 2018-09-06)
    + cl.commune.chillan  geo_admin: under cl.region.nuble  [2018-09-06, ∞)
    + cl.plant.antuco_hydro  geo_admin: under cl.commune.antuco  [1981-01-01, ∞)
    + cl.plant.chillan_solar  geo_admin: under cl.commune.chillan  [2016-04-01, ∞)
  creates cl.commune.antuco, cl.commune.chillan, cl.plant.antuco_hydro, cl.plant.chillan_solar, cl.region.biobio, cl.region.nuble

Nothing has changed: run apply with --execute to carry out the plan.
```

Each line gives a version: `+` for an insert, its subject, what it states, and its validity
period, `[from, to)`, where `-∞` and `∞` are open ends. `apply --execute` carries the plan out, in
one transaction, once every rule of the registry holds:

```console
$ combupy apply --execute
cl.curated: 15 inserts
...
The plan is carried out.
```

The dataset owns exactly the facts its folder states. Applying the folder again changes nothing:

```console
$ combupy apply
cl.curated: nothing to change

Nothing has changed: run apply with --execute to carry out the plan.
```

## Recording a change

Chillán Solar grew from 3 to 9 MW on 1 January 2021. Rather than overwrite its capacity, end its
version on that day and add a version from it:

```{code-block} text
:caption: `data/cl.curated/attribute/power_plant.tsv`
:emphasize-lines: 3-4

key	valid_from	valid_to	capacity_mw	technology
cl.plant.antuco_hydro	1981-01-01		320	hydro
cl.plant.chillan_solar	2016-04-01	2021-01-01	3	solar
cl.plant.chillan_solar	2021-01-01		9	solar
```

The plan closes the old version, `~`, from its old validity period to its new one, and inserts the
new version:

```console
$ combupy apply --execute
cl.curated: 1 insert, 1 close
  attributes:
    ~ cl.plant.chillan_solar  power_plant: capacity_mw=3 technology=solar  [2016-04-01, ∞) → [2016-04-01, 2021-01-01)
    + cl.plant.chillan_solar  power_plant: capacity_mw=9 technology=solar  [2021-01-01, ∞)

The plan is carried out.
```

The registry keeps both versions, so readers still see what was true before the change. In
{doc}`the last part <reads>`, you read it.
