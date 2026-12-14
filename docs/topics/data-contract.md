---
description: The TSV data contract - the files of a dataset folder, their columns and cells, how periods are written, the problems reading reports, and how validate and apply use folders.
---

# The TSV data contract

The **data contract** is the file format a desired state is written in: a folder of TSV files per
dataset. Curated data lives in plain text, under version control, and `combupy apply` syncs it. The
files hold keys, never ids, so they are readable and stable.

## A dataset folder

A dataset folder holds a `_dataset.tsv`, and a folder for each kind of fact it states:

| File | Columns | Each row is |
| --- | --- | --- |
| `_dataset.tsv` | `field`, `value` | one of the dataset's fields |
| `entity/<entity type>.tsv` | `key`, `name`, `exists_from`, `exists_to` | a claim of an entity of the type |
| `attribute/<entity type>.tsv` | `key`, `valid_from`, `valid_to`, then the attributes the type declares itself | a version of those attributes |
| `hierarchy/<hierarchy>.tsv` | `child`, `parent`, `valid_from`, `valid_to` | an edge; with no parent, the child is a root |
| `relation/<relation>.tsv` | its entity columns, `valid_from`, `valid_to`, then its other columns | a version of the relation |
| `alias/<scheme>.tsv` | `key`, `code`, `valid_from`, `valid_to` | an alias in the scheme the file names |

`<entity type>`, `<hierarchy>` and `<relation>` are codes of the catalog. A scheme is the file's
name without `.tsv`, dots included: `alias/cl.cut.tsv` holds the scheme `cl.cut`. A folder may leave
out any file but `_dataset.tsv`, and anything else in it is a problem, except hidden files.

The dataset folders of a project live in its data folder, `data/` by default (the `DATA_DIR`
setting), at any depth: every folder holding a `_dataset.tsv` is one. At the root of the data
folder, beside them, the **ticker files**, `tickers.tsv` and `ticker_dimensions.tsv`, declare the
project's tickers, in the same TSV format: the {doc}`ticker files reference
</reference/ticker-files>` describes them.

## `_dataset.tsv`

`_dataset.tsv` gives the dataset's fields, one per row:

```{code-block} text
:caption: `data/cen.plants/_dataset.tsv`

field	value
key	cen.plants
kind	source
priority	100
timezone	America/Santiago
description	Power plants, as the grid operator lists them.
```

| Field | Value |
| --- | --- |
| `key` | the dataset's key: required |
| `kind` | `curated`, `source` or `derived`: required |
| `priority` | a whole number, 0 by default; readers see the dataset with the lowest number |
| `timezone` | the time zone of the dataset's plain dates, `TIME_ZONE` by default |
| `description` | what the dataset holds |

## Files and cells

A file is UTF-8 text: a header line, then a row per line, with cells separated by tabs. Lines may
end in CRLF, blank lines are skipped, and cells are trimmed.

Each file's columns follow from the catalog, so adding an attribute to an entity type adds a
column to its attribute file, with no other work. A file may give its columns in any order, and
may leave out the columns of attributes declared with `null=True`. `combupy.data_contract.header`
gives a file's columns, from the project's root:

```console
$ python -c 'from combupy.data_contract import header; print(*header("attribute/power_plant.tsv"))'
key valid_from valid_to capacity_mw technology
```

An attribute file holds only the attributes its entity type declares itself: an attribute that a
type inherits goes in its parent type's file. A row gives one version of all of them, from one
dataset, as readers see it whole.

Cells hold:

- keys, never ids: a `Reference` attribute's column, named after the attribute, holds the key of
  the entity it names, and a relation's entity column the key of its entity;
- a code, in a `Code` attribute's column;
- an attribute's value as its type reads it, such as `true` for a `Boolean` or `2019-03-01` for a
  `Date` (see {doc}`registry`).

An empty cell is null.

## Periods

Every period is a half-open interval `[from, to)`: its `*_to` cell is the first instant the
version no longer holds. A change on 6 September 2018 ends the old row's period on `2018-09-06`,
and starts the new row's period on `2018-09-06`:

```{code-block} text
:caption: `data/cl.curated/hierarchy/geo_admin.tsv`

child	parent	valid_from	valid_to
cl.commune.chillan	cl.region.biobio		2018-09-06
cl.commune.chillan	cl.region.nuble	2018-09-06	
```

- A plain date is the start of that day in the dataset's time zone: its `timezone` field, else the
  `TIME_ZONE` setting.
- A full ISO timestamp, such as `2018-09-06T12:00:00-03:00`, is taken as written. Without an
  offset, it is local to the dataset's time zone too.
- An empty `*_from` or `*_to` cell is an open end: since always, or until further notice.

A claim's period, from `exists_from` to `exists_to`, is the lifetime the dataset gives the entity.

## Problems

Reading a folder collects every problem it meets, rather than stopping at the first, each with its
file, line and column: an unknown file or column, a missing required column, a value that can't be
read. A row with a problem is left out, as is every row of a file whose header has one, and the
rest of the folder is still read. `combupy validate` prints them as `path:line: column: message`,
and a problem with a whole file as `path: message`:

```text
data/bad/attribute/power_plant.tsv:1: colour: unknown column; this file's columns are key, valid_from, valid_to, capacity_mw, technology
data/bad/entity/power_plant.tsv:2: exists_from: '2020-13-01' is not a date or an ISO timestamp
data/bad/notes.txt: unknown file; a dataset folder holds only _dataset.tsv and the folders alias, attribute, entity, hierarchy and relation
```

Reading checks what each row says on its own. The registry's rules check facts against each
other: overlapping versions, facts outside their entities' lifetimes, hierarchy rules, the types of
references.

## Validating folders

`combupy validate [FOLDER...]` checks dataset folders offline, without the database: it reads each
folder and checks the rules among its own facts, against the lifetimes and types its own claims
give. With no folder, it checks every dataset folder in the data folder.

A key that a folder references without claiming it may be claimed by another dataset, so it is no
error, but a warning: nothing else about it can be checked offline.

```text
data/cen.plants: warning: cl.commune.chillan: cen.plants references it but doesn't claim it, so another dataset must claim it
data/cen.plants: 3 facts, 0 errors, 1 warning
```

With no folder, it checks the ticker files too, if the data folder holds them, and prints a line
for them: `data: 1 ticker, 0 errors, 0 warnings`.

`validate` exits with 1 if any folder has an error; warnings alone exit with 0. Because it checks
each folder on its own, it is stricter than a sync, which checks the whole registry: a fact outside
the lifetime that its own folder claims for an entity is an error, even where another dataset's
claim makes the lifetime longer.

## Applying folders

`combupy apply [FOLDER...]` shows the plan that makes the registry match the folders, and changes
nothing; `--execute` carries it out. With no folder, it applies every dataset folder in the data
folder, which brings the registry in line with all the curated data, and the ticker files, if the
data folder holds them: their ticker plan follows the datasets' plans, and is carried out in the
same transaction.

It first reads every folder, and refuses them all, with every problem listed, if any folder has a
problem or two folders are the same dataset. Then it syncs the folders' desired states as one write
(see {doc}`sync`): the rules check the registry as all the folders leave it, so folders may
reference each other's entities, in any order. A plan that breaks a rule changes nothing, and exits
with 1 with every violation.

- `--no-delete` keeps the versions that the folders no longer state, instead of deleting them, to
  add data without removing what the files leave out.
- `--json` prints the plans and violations as JSON, for scripts and coding agents.

The {doc}`command reference </reference/commands>` describes both formats.

## From Python

`combupy.data_contract` reads folders with the project's catalog and `TIME_ZONE`, never touching the
database:

- `read_folder(folder)` returns a `FolderReading`: its `problems`, its `state`, which holds what
  the rows without a problem state, and `desired_state()`, which returns the folder's desired state
  or raises `DataContractError` listing every problem;
- `validate_folder(folder)` returns a `FolderValidation`: the folder's `reading`, its rule
  `violations`, the keys it references without claiming them (`unclaimed`), and its number of
  `errors`;
- `dataset_folders(root)` finds every dataset folder under `root`.

```python
from combupy.data_contract import read_folder
from combupy.sync import sync

plan = sync(read_folder("data/cl.curated").desired_state(), dry_run=True)
```
