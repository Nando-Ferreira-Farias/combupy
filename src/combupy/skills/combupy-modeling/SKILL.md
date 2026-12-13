---
name: combupy-modeling
description: Use when declaring or changing a combupy catalog (entity types, attributes, code tables, relations, hierarchies, hierarchy rules), when migrating the registry with makemigrations and migrate, or when a combupy command reports catalog mistakes.
---

# Changing a combupy catalog

The **catalog** is the project's declared structure: Python classes, like Django models, in the
modules the MODELS setting lists. Migrations turn it into the registry's tables and catalog rows.
Run commands from the project's folder as `combupy <command>` (`uv run combupy <command>` in a uv
project); `combupy help <command>` lists a command's options.

## Steps

1. Find the models. MODELS is in the settings module (the `settings_module` that `[tool.combupy]`
   in `pyproject.toml` names), unless `COMBUPY_MODELS` overrides it. Done when you know the module
   each declaration goes in; a new module counts once MODELS lists it.
2. Declare the change, each kind of declaration as [catalog.md](catalog.md) shows it. Done when
   every entity type, attribute, code table, relation, hierarchy and hierarchy rule the task needs
   is declared, and every existing code is unchanged (see Codes below).
3. Write the migration: `combupy makemigrations -m "<what changed>"`. It needs DATABASE_URL
   (`COMBUPY_DATABASE_URL`), but changes nothing in the registry. It reports every catalog mistake
   at once and exits 2: fix them all, then rerun. Done when it prints `Wrote <file>` with the new
   migration's path. `No changes detected.` means MODELS doesn't reach the change.
4. Read the migration. A declaration taken out of the catalog becomes a drop, and its data goes
   with it. Done when every operation in the file is one the task asked for.
5. Migrate: `combupy migrate`. Done when it prints `Applied <revision>: <message>` for the new
   migration. To take a project migration back, `combupy migrate <revision>` unapplies the
   migrations after the one named (`zero`: all of them), printing `Unapplied <revision>: ...`.
6. Check. Done when `combupy makemigrations --check` exits 0 with `No changes detected.` and, if
   the project has dataset folders, `combupy validate` reports 0 errors. A catalog change changes
   the data contract (a new attribute is a new column of its type's attribute file): fix the
   folders with the combupy-data skill.

## What the catalog holds you to

- Codes. A code is how the database and the data contract name a declaration: an entity type's
  code names its attribute table and its `entity/<code>.tsv` and `attribute/<code>.tsv` files, and
  a hierarchy's, relation's or code table's code names its table or file. `combupy makemigrations`
  reads a changed code as one declaration removed and another added, so keep codes as first
  written.
- Entity types. Subclassing an **entity type** makes it the parent type: an entity of a subtype
  counts as its parent type everywhere, in hierarchy rules, `Reference` columns and reads. An
  **abstract type** only groups subtypes; no entity has it as its own type. A **key** never
  means two kinds of thing: a claim may narrow an entity to a subtype of its type, but a claim
  that gives it a type off its lineage (a type and the types above it) is refused. To split a
  type, declare the subtypes and migrate, then claim each entity with its subtype (move its rows
  to `entity/<subtype>.tsv` and apply), then make the parent abstract and migrate again.
- Attributes. An **attribute** is required unless declared with `null=True`: every version must
  give it a value. A subtype adds attributes to its parent type's and can't redeclare one.
  Attributes suit values that rarely change; each change is a new version.
- Hierarchy rules. A **hierarchy rule** matches subtypes on both sides, and `(None, Type)` makes
  `Type` a root type. Every **edge** a dataset states must follow a rule, so add the rule before
  the data that needs it.
- Relations. A **relation**'s `Reference` columns are its entity columns: together they identify a
  version, and never hold null. Readers get every dataset's rows, with no priority.

For the exact behaviour of a declaration, read the docstrings: `python -m pydoc combupy.models`.
