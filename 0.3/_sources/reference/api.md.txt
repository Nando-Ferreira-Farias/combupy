---
description: combupy's Python API, from its docstrings - the catalog's classes, reads, sync and versioned writes, the data contract, time series and their queries, settings and commands.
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
   :members: as_of, current_instant, entities, entity, by_alias, Manager, QuerySet, LOOKUPS, QueryError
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

## The datasets: `combupy.datasets`

```{eval-rst}
.. automodule:: combupy.datasets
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
   :members: Violation, RuleViolationError, RuleContext, check, check_offline, UnclaimedReference
```

## Time series: `combupy.timeseries`

The time-series API needs `combupy[timeseries]`, and `TIMESERIES` on. The
{doc}`time series topic guide </topics/timeseries>` and the
{doc}`query model topic guide </topics/queries>` explain it.

```{eval-rst}
.. automodule:: combupy.timeseries
   :members:
```

The modules below make up `combupy.timeseries`. Each lists the names it holds beyond those that
`combupy.timeseries` exports, for tools and extensions that work inside a caller's transaction,
or with the ticker files.

### Ticker definitions: `combupy.timeseries.definitions`

```{eval-rst}
.. automodule:: combupy.timeseries.definitions
   :members: RefusedError, PointKind, Storage, RefusedValue, entity_value, text_value, required, problems, code_problem, value_type_problem, time_axis_mode_problem, data_table_problem, dimension_name_problem, FROZEN_FIELDS, frozen_problems, dimension_changes, change_problems, entity_problem, dimensions_named, DIMENSION_KINDS, POINT_COLUMNS, TICKER_TABLES
```

### The tickers in the database: `combupy.timeseries.store`

```{eval-rst}
.. automodule:: combupy.timeseries.store
   :members: transaction, TickerStore, TickerCounts
```

### Data tables: `combupy.timeseries.data_tables` and `combupy.timeseries.tables`

```{eval-rst}
.. automodule:: combupy.timeseries.data_tables
   :members:

.. automodule:: combupy.timeseries.tables
   :members:
```

### Writing points: `combupy.timeseries.points`

```{eval-rst}
.. automodule:: combupy.timeseries.points
   :members: PointWriter
```

### DataFrames: `combupy.timeseries.frames`

```{eval-rst}
.. automodule:: combupy.timeseries.frames
   :members: is_frame, column_names, rows, Column, column_type, pandas_frame, polars_frame
```

### The query model: `combupy.timeseries.query_model`

The {doc}`query model reference <query-model>` describes its JSON shape.

```{eval-rst}
.. automodule:: combupy.timeseries.query_model
   :members: NUMERIC_VALUE_TYPES, OPERATION_FORMS, OPERATIONS, WORDS, ALL_ISSUES, KNOWN_AT_NOW, ISSUE_WORDS, ISSUE_MODES, dimension_problems
```

### Building, compiling and reading queries

```{eval-rst}
.. automodule:: combupy.timeseries.builder

.. automodule:: combupy.timeseries.compiler
   :members: compile_query, Compiled

.. automodule:: combupy.timeseries.reads
   :members: INSTANT_COLUMNS
```

### The ticker files: `combupy.timeseries.ticker_files`

The {doc}`ticker files reference <ticker-files>` describes the files.

```{eval-rst}
.. automodule:: combupy.timeseries.ticker_files
   :members:
```

### The ticker plan: `combupy.timeseries.ticker_plan`

```{eval-rst}
.. automodule:: combupy.timeseries.ticker_plan
   :members:
```

## The HTTP API: `combupy.web`

The HTTP API needs `combupy[api]`.

```{eval-rst}
.. automodule:: combupy.web
   :members: get_asgi_application, get_wsgi_application
```

### Declaring routes: `combupy.web.routing`

```{eval-rst}
.. automodule:: combupy.web.routing
   :members: route, include, ApiRoute
```

### The built-in routes: `combupy.web.api`

```{eval-rst}
.. automodule:: combupy.web.api
   :members: api_routes
```

### Parameters and paging: `combupy.web.parameters` and `combupy.web.paging`

```{eval-rst}
.. automodule:: combupy.web.parameters
   :members: Parameters, TimeZoneParameters, AsOfParameters, RangeParameters, IssueParameters,
      ISSUE_PARAMETERS, read_with, NumericId, Undeclared, FORMAT_PARAMETER, parameter_error,
      malformed, malformed_parameter, malformed_parameters

.. automodule:: combupy.web.paging
   :members: PageParameters, KeysetPageParameters, cursor, read_cursor, read_key_cursor,
      not_a_cursor
```

### Answers and errors: `combupy.web.responses` and `combupy.web.problems`

```{eval-rst}
.. automodule:: combupy.web.responses
   :members: ResponseModel, Page, JsonValue, Described, json_response, json_body

.. automodule:: combupy.web.problems
   :members: Problem, ProblemItem, ProblemError, not_found_if_missing
```

### Formats: `combupy.web.formats`

Arrow and Parquet need `combupy[arrow]`.

```{eval-rst}
.. automodule:: combupy.web.formats
   :members: Format, chosen_format, JSON_ONLY
```

### The OpenAPI document: `combupy.web.openapi`

```{eval-rst}
.. automodule:: combupy.web.openapi
   :members: openapi_document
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
