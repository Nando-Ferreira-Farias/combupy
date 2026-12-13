---
name: combupy-data
description: Use when writing or correcting a combupy dataset folder (the TSV data contract of _dataset.tsv, entity/, attribute/, hierarchy/, relation/ and alias/ files), validating it, applying it to the registry with apply and apply --execute, or tracing where an entity's value comes from with show.
---

# Loading and correcting combupy data

A **dataset** is a source of facts. Its folder of TSV files, written in the **data contract**,
states its **desired state**: everything the dataset says, as it should stand in the registry.
Applying a folder is a **sync**: the registry's facts of that dataset come to match the folder
exactly, and every other dataset stays as it is. Run commands from the project's folder as
`combupy <command>` (`uv run combupy <command>` in a uv project); `combupy help <command>` lists a
command's options.

## Steps

1. Pick the dataset. Dataset folders sit in DATA_DIR (default `data/`), one per dataset, each with
   a `_dataset.tsv` naming its key. Done when you know which dataset states the facts the task is
   about. To correct what a source says, state the correction in a curated dataset with a lower
   **priority** number than the source's (the lowest number wins): the source's own folder stays
   as the source gives it, and the correction outlives the source's next sync.
2. Write the rows, each file as [data-contract.md](data-contract.md) lays it out. Done when every
   fact the task needs is a row, and each change of a fact ends one version and starts the next on
   the same date (see Periods there).
3. Validate: `combupy validate <folder>`, offline. It prints each problem with its file, line and
   column, and ends with `<folder>: N facts, E errors, W warnings`. A warning names a key the
   folder references without claiming it: right when another dataset claims it. Done when E is 0.
4. Read the plan: `combupy apply <folder>` changes nothing and prints the **plan**, dataset by
   dataset: `+` an insert, `~` a close (old period, then new period), `-` a delete, then the
   entities it creates and removes. Add `--json` to read it as data. It needs DATABASE_URL
   (`COMBUPY_DATABASE_URL`) and a migrated registry (`combupy migrate`). Done when every entry is
   one the task intended, each delete above all: a fact the folder no longer states.
5. Apply: `combupy apply --execute <folder>`. Done when it ends with `The plan is carried out.`
   To add rows and keep the versions the folder no longer lists, run
   `combupy apply --execute --no-delete <folder>` instead.
6. Check what readers see: `combupy show <key> --as-of <date>` for an entity the change touched.
   Done when the versions marked `*` are the ones the task meant readers to see.

Without a folder, `combupy validate` and `combupy apply` take every dataset folder in DATA_DIR.
Apply folders that reference each other's entities together, in one `combupy apply`: the rules
check the registry as all of them leave it.

## When apply refuses

`combupy apply` exits 1 and changes nothing when a folder has a problem or the plan breaks a rule,
and lists every violation: fix them all, then rerun. A violation shows under the dataset that
holds the broken fact, which may not be the dataset applied.

- A **fact** lies within the **lifetime** of every entity it names. Ending a claim (`exists_to`)
  means ending every fact about the entity by then, in every dataset.
- An **entity** goes when its last **claim** goes, and only if no dataset still references it.
- A **key** never means two kinds of thing. Moving an entity's row to `entity/<subtype>.tsv`
  narrows it to a subtype of its type, keeping its key and facts; a type off its lineage (a type
  and the types above it), such as a sibling subtype, is refused.
- An **alias** (scheme, code) means one entity at a time, across all datasets.
- Every edge follows the hierarchy rules, and the edges of all datasets together form no cycle.

## Readers and priority

Readers see, for each attribute table and for each entity's place in a hierarchy, the **version**
from the dataset with the lowest priority number (ties: the lowest dataset key). They take that
dataset's whole attribute row, never columns mixed from several datasets: a correction states every
attribute of its file's row, not only the one it fixes. An entity's name comes from its
highest-priority claim, and its lifetime spans all its claims.

To write facts from Python instead of folders, read `python -m pydoc combupy.sync`.
