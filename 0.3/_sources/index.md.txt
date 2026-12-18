---
description: combupy is a Django-style Python framework for a temporal, multi-source registry of real-world entities on PostgreSQL, with time series of those entities on TimescaleDB, and an HTTP API that serves both. Readers ask what was true at an instant, according to the best source.
---

# combupy

combupy is a Django-style Python framework for a temporal, multi-source registry of real-world
entities on PostgreSQL. Readers ask what was true at an instant, according to the best source.
Time series of those entities live beside the registry, on TimescaleDB, and a query sums them over
a hierarchy as it stood at any instant. An HTTP API serves both, read-only, to programs in any
language.

## How the documentation is organised

- The [tutorial](tutorial/index.md) takes you step by step from a new project to reading your
  registry as of an instant, then querying time series of its entities, and serving both over
  HTTP. Start here if you are new to combupy.
- The [topic guides](topics/index.md) explain combupy's concepts in depth.
- The [how-to guides](howto/index.md) are recipes for common changes to a catalog, its data, its
  time series and its HTTP API, and for deploying the API.
- The [reference](reference/index.md) describes every command, every setting, the query model,
  the ticker files, every route of the HTTP API and the Python API.
- The [release notes](releases/index.md) list what changed in each release.

```{toctree}
:hidden:

tutorial/index
topics/index
howto/index
reference/index
releases/index
```
