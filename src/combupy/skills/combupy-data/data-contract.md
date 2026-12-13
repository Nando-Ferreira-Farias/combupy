# The data contract

A dataset folder holds one file per kind of fact and per entity type, hierarchy, relation or alias
scheme. Each file's columns follow from the catalog, so a new attribute is a new column.

| File | Columns | Rows are |
| --- | --- | --- |
| `_dataset.tsv` | `field`, `value` | the dataset's fields, one per row |
| `entity/<entity type>.tsv` | `key`, `name`, `exists_from`, `exists_to` | **claims** |
| `attribute/<entity type>.tsv` | `key`, `valid_from`, `valid_to`, then the attributes that entity type declares itself | **versions** of its attributes |
| `hierarchy/<hierarchy>.tsv` | `child`, `parent`, `valid_from`, `valid_to` | **edges**; an empty `parent` makes the child a root |
| `relation/<relation>.tsv` | its entity columns, `valid_from`, `valid_to`, then its other columns | versions of the **relation** |
| `alias/<scheme>.tsv` | `key`, `code`, `valid_from`, `valid_to` | **aliases** in the scheme the file's name gives (`alias/cl.cut.tsv` is the scheme `cl.cut`) |

`<entity type>`, `<hierarchy>` and `<relation>` are codes from the catalog. To print the header line
of any file as the project's catalog makes it, run the project's Python from the project's folder:

```sh
python -c 'from combupy.data_contract import header; print(*header("attribute/plant.tsv"), sep="\t")'
```

## Cells

- A file is UTF-8 text, a header line then one row per line, cells separated by TABs. Columns may
  come in any order.
- Rows hold keys, never ids. A `Reference` attribute's column, named after the attribute, holds the
  entity's **key**; a `Code` attribute's column holds the code.
- An attribute file holds only the attributes its entity type declares itself. An attribute a type
  inherits goes in its parent type's file: a commune's `area_km2`, declared by `admin_area`, goes in
  `attribute/admin_area.tsv`.
- An empty cell is null, and a period's empty cell an open end. A version gives every attribute
  not declared with `null=True`; the columns of those attributes may be left out of the file.
- A key is an entity's permanent name across all datasets, such as `cl.commune.chillan`: two
  datasets that claim the same key describe the same **entity**.

## Periods

Every period is a half-open **validity period** `[from, to)`: `valid_to` (or `exists_to`) is the
first instant the version no longer holds. A change on 2018-09-06 ends the old row with
`valid_to` 2018-09-06 and starts the new row with `valid_from` 2018-09-06.

- A plain date is the start of that day in the dataset's `timezone` (else the TIME_ZONE setting).
  A full ISO timestamp is accepted too.
- An empty `*_from` or `*_to` cell is an open end: since always, or until further notice.
- One dataset's versions of one fact never overlap, and every fact lies within the **lifetime** of
  each entity it names, as the claims give it.

## `_dataset.tsv`

| Field | Value |
| --- | --- |
| `key` | the dataset's key, required |
| `kind` | `curated`, `source` or `derived`, required |
| `priority` | an integer, default 0; readers see the dataset with the lowest number |
| `timezone` | the time zone of the dataset's plain dates, default TIME_ZONE |
| `description` | what the dataset holds |

## Example

The dataset `cl.curated`, for the catalog of the combupy-modeling skill's examples: Ñuble splits
from Biobío on 2018-09-06, which moves Chillán and changes its `cl.cut` code.

`data/cl.curated/_dataset.tsv`:

```tsv
field	value
key	cl.curated
kind	curated
priority	0
timezone	America/Santiago
description	Chile's regions, communes and power plants, kept by hand.
```

`data/cl.curated/entity/country.tsv`:

```tsv
key	name	exists_from	exists_to
cl	Chile		
```

`data/cl.curated/entity/region.tsv`:

```tsv
key	name	exists_from	exists_to
cl.region.biobio	Biobío		
cl.region.nuble	Ñuble	2018-09-06	
```

`data/cl.curated/entity/commune.tsv`:

```tsv
key	name	exists_from	exists_to
cl.commune.concepcion	Concepción		
cl.commune.chillan	Chillán		
```

`data/cl.curated/entity/company.tsv`:

```tsv
key	name	exists_from	exists_to
cl.company.andes	Andes Energía		
```

`data/cl.curated/entity/plant.tsv`:

```tsv
key	name	exists_from	exists_to
cl.plant.nuble_solar	Ñuble Solar	2019-03-01	
```

`data/cl.curated/attribute/admin_area.tsv`:

```tsv
key	valid_from	valid_to	area_km2
cl.commune.chillan			511.2
```

`data/cl.curated/attribute/region.tsv`:

```tsv
key	valid_from	valid_to	capital
cl.region.biobio			cl.commune.concepcion
cl.region.nuble	2018-09-06		cl.commune.chillan
```

`data/cl.curated/attribute/plant.tsv`, where the plant grows on 2022-06-01:

```tsv
key	valid_from	valid_to	technology	capacity_mw	commissioned
cl.plant.nuble_solar	2019-03-01	2022-06-01	solar	40	2019-03-01
cl.plant.nuble_solar	2022-06-01		solar	55	2019-03-01
```

`data/cl.curated/hierarchy/geo_admin.tsv`:

```tsv
child	parent	valid_from	valid_to
cl			
cl.region.biobio	cl		
cl.region.nuble	cl	2018-09-06	
cl.commune.concepcion	cl.region.biobio		
cl.commune.chillan	cl.region.biobio		2018-09-06
cl.commune.chillan	cl.region.nuble	2018-09-06	
cl.plant.nuble_solar	cl.commune.chillan	2019-03-01	
```

`data/cl.curated/relation/ownership.tsv`:

```tsv
owner	plant	valid_from	valid_to	share
cl.company.andes	cl.plant.nuble_solar	2019-03-01		1
```

`data/cl.curated/alias/cl.cut.tsv`:

```tsv
key	code	valid_from	valid_to
cl.commune.chillan	08401		2018-09-06
cl.commune.chillan	16101	2018-09-06	
```
