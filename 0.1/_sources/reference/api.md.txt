---
description: combupy's Python API, from its docstrings - the catalog's classes, reads, sync and versioned writes, the data contract, settings and commands.
---

# Python API

This page is generated from combupy's docstrings.

## `combupy`

```{eval-rst}
.. automodule:: combupy
   :members:
```

## Declaring the catalog: `combupy.models`

```{eval-rst}
.. automodule:: combupy.models
   :members: EntityType, Attribute, Text, Integer, Numeric, Float, Boolean, Date, Timestamp, Code, Reference, CodeTable, Relation, Hierarchy, HierarchyRules, DoesNotExist, MultipleEntitiesReturned
```

## The checked catalog: `combupy.catalog`

```{eval-rst}
.. automodule:: combupy.catalog
   :members: load_catalog, Catalog, CatalogError
```

## Reading entities: `combupy.query`

```{eval-rst}
.. automodule:: combupy.query
   :members: as_of, current_instant, Manager, QuerySet, LOOKUPS, QueryError
```

## Reading hierarchies: `combupy.hierarchies`

```{eval-rst}
.. automodule:: combupy.hierarchies
   :members:
```

## Reading relations: `combupy.relations`

```{eval-rst}
.. automodule:: combupy.relations
   :members:
```

## Every dataset's facts: `combupy.entity_facts`

```{eval-rst}
.. automodule:: combupy.entity_facts
   :members:
```

## Sync and versioned writes: `combupy.sync`

```{eval-rst}
.. automodule:: combupy.sync
   :members:
   :imported-members:
```

## The data contract: `combupy.data_contract`

```{eval-rst}
.. automodule:: combupy.data_contract
   :members:
```

## The rules: `combupy.rules`

```{eval-rst}
.. automodule:: combupy.rules
   :members: Violation, RuleViolationError, check, check_offline, UnclaimedReference
```

## Instants and periods: `combupy.periods`

```{eval-rst}
.. automodule:: combupy.periods
   :members:
```

## Settings: `combupy.conf`

```{eval-rst}
.. automodule:: combupy.conf
   :members: load_settings, Settings, SettingsError
```

## The registry: `combupy.registry`

```{eval-rst}
.. automodule:: combupy.registry
   :members:
```

## Commands: `combupy.cli`

```{eval-rst}
.. automodule:: combupy.cli
   :members:
```
