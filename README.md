# combupy

combupy is a Django-style Python framework for a temporal, multi-source registry of real-world
entities on PostgreSQL, with time series on TimescaleDB. You declare your catalog (entity types, attributes, relations, code tables
and hierarchies) as Python classes, write each dataset as a folder of TSV files, and ask what was
true at any instant, according to the best dataset.

- **Catalog as code.** `makemigrations` and `migrate` turn the catalog into tables on any
  PostgreSQL 15 or later, managed services included.
- **History is kept.** Every fact holds for a validity period. A change closes the current version
  and opens a new one, so you can still read what was true before.
- **Many datasets, one answer.** Several datasets can state facts about the same entity, and
  readers see the dataset with the lowest priority number.
- **Safe by default.** `combupy apply` shows the plan of a sync. `apply --execute` carries it out
  in one transaction, once every rule holds.
- **Time series.** Tickers hold points by dimensions that can be the registry's entities, and
  forecasts keep every issue. One query model, built in Python or written as JSON, filters,
  reduces, pivots and resamples them, in one SQL statement.
- **HTTP API.** `combupy runserver` serves the registry and the time series, read-only, to any
  program that speaks HTTP: entities as of any instant, and points as JSON, CSV, Arrow or Parquet,
  described by an OpenAPI document.

combupy 0.3 adds the HTTP API, which the
[HTTP API tutorial](https://nando-ferreira-farias.github.io/combupy/stable/tutorial/api.html)
walks through.

## Installation

combupy needs Python 3.12 or later.

```console
pip install combupy
```

Time series also need TimescaleDB, and the `timeseries` extra: `pip install "combupy[timeseries]"`.

The HTTP API needs the `api` extra, `pip install "combupy[api]"`, and points as Arrow or Parquet
also the `arrow` extra. A project that `startproject` writes depends on `combupy[api]`.

## Quick start

Start a project, as you would with Django, and give it a PostgreSQL database:

```console
combupy startproject grid
cd grid
export COMBUPY_DATABASE_URL=postgresql://user:password@localhost/grid
```

`startproject` also installs combupy's agent skills into `.claude/skills/`, so that a coding agent
knows how to use combupy from the start.

Declare your catalog in `grid/models/`, then create its tables:

```console
combupy makemigrations -m "First catalog"
combupy migrate
```

Put a dataset folder under `data/`. `validate` checks it offline, `apply` shows the plan, and
`apply --execute` carries it out:

```console
combupy validate
combupy apply
combupy apply --execute
```

Read the registry as it stood at an instant, here with an entity type `Commune` from your catalog:

```python
from datetime import UTC, datetime

from grid.models import Commune

for commune in Commune.objects.as_of(datetime(2019, 6, 1, tzinfo=UTC)):
    print(commune.key, commune.name)
```

Serve the registry over HTTP, for development. The OpenAPI document is at
`http://127.0.0.1:8000/openapi.json`:

```console
combupy runserver
```

The [documentation](https://nando-ferreira-farias.github.io/combupy/) starts with a tutorial that
takes you through each step.

## Links

- [Documentation](https://nando-ferreira-farias.github.io/combupy/)
- [Source code](https://github.com/Nando-Ferreira-Farias/combupy)
- [Issue tracker](https://github.com/Nando-Ferreira-Farias/combupy/issues)

combupy is released under the
[MIT licence](https://github.com/Nando-Ferreira-Farias/combupy/blob/main/LICENSE).
