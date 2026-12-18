---
description: Part 1 of the tutorial - create a project with `combupy startproject`, set its time zone, and give it a PostgreSQL database.
---

# Part 1: Starting a project

## Creating a project

In the folder where you keep your code, create a project named `grid`, and go into it:

```console
$ combupy startproject grid
Created the grid project in grid.
$ cd grid
```

`startproject` lays out a project, as Django's `startproject` does:

- `pyproject.toml` describes the project. Its `[tool.combupy]` table names the settings module,
  `grid.settings`, and marks the folder as the project's root: combupy finds the project from the
  folder you run it in, or from any folder under it.
- `grid/` is the project's Python package. `grid/settings.py` holds its settings, and the package
  `grid/models/` its catalog. Its server files, `grid/urls.py`, `grid/asgi.py` and `grid/wsgi.py`,
  serve the project over HTTP, as {doc}`the last part <api>` does.
- `migrations/` holds the migrations that turn the catalog into tables.
- `data/` holds the datasets, a folder each.
- `.claude/skills/` holds combupy's agent skills, which teach a coding agent, such as Claude Code,
  to do what this tutorial does: change the catalog and the data, load time series, and query
  them. `combupy skills install` updates them after you upgrade combupy.

Run the tutorial's commands from the project's root, the folder `grid` you are in now.

## Setting the time zone

combupy stores instants. Where a dataset gives a plain date, such as `2018-09-06`, the date means
the start of that day in the project's time zone, the `TIME_ZONE` setting. It is UTC by default.
Chile's data is written in Chilean days, so open `grid/settings.py` and set `TIME_ZONE`:

```{code-block} python
:caption: `grid/settings.py`
:emphasize-lines: 9

"""Settings of the grid combupy project.

`COMBUPY_<NAME>` environment variables override the settings here. Keep secrets out of this
file: give the URL of the PostgreSQL database that holds the registry in COMBUPY_DATABASE_URL,
e.g. `postgresql://user:password@localhost/grid`.
"""

# The time zone in which plain dates in datasets mean local days.
TIME_ZONE = "America/Santiago"

# The modules that declare the catalog.
MODELS = ["grid.models"]

# The folder of the dataset folders, and the folder of the migrations, from the project's root.
DATA_DIR = "data"
MIGRATIONS_DIR = "migrations"

# The PostgreSQL schema that holds the registry.
REGISTRY_SCHEMA = "registry"

# The pool of connections to the database: how many stay open, how many more may open while they
# are all in use, and how many seconds a read waits for one when every connection is in use.
DATABASE_POOL_SIZE = 5
DATABASE_POOL_MAX_OVERFLOW = 10
DATABASE_POOL_TIMEOUT = 30

# The modules of the project's own combupy commands.
COMMANDS: list[str] = []

# Time series, on TimescaleDB: install combupy[timeseries] before you turn them on. Their schema,
# and the length of time each chunk of a data table covers, such as "7 days" or "12 hours".
TIMESERIES = False
TIMESERIES_SCHEMA = "timeseries"
TIMESERIES_CHUNK_INTERVAL = "7 days"

# The module of the project's routes, which its web application serves (combupy[api]).
ROOT_URLCONF = "grid.urls"

# Whether the web application's answer to an unexpected error shows the exception and its
# traceback. Turn it on only to develop.
DEBUG = False

# The origins whose web pages may call the web application from a browser, such as
# "https://dashboard.example.com".
CORS_ALLOWED_ORIGINS: list[str] = []

# The lists of the HTTP API come in pages: the number of results a page holds when a request
# gives no limit, and the most a request may ask for.
API_PAGE_LIMIT = 100
API_MAX_PAGE_LIMIT = 1000

# The most rows a response of points of the HTTP API holds: a query that reads more is refused.
API_MAX_POINTS = 1_000_000
```

combupy also prints instants in this time zone, and an instant at the start of a day as a plain
date.

## Giving the project a database

combupy keeps the registry in a schema of a PostgreSQL database, `registry` by default. Give the
database's URL in the `COMBUPY_DATABASE_URL` environment variable, with your own user, password,
host and database:

```console
$ export COMBUPY_DATABASE_URL=postgresql://user:password@localhost/grid
```

An environment variable `COMBUPY_<NAME>` overrides the setting `<NAME>` wherever else it is
written. That keeps the database's password out of the settings module, and so out of version
control. The {doc}`settings topic guide </topics/settings>` describes every way to give a setting.

The project is ready. In {doc}`the next part <catalog>`, you declare what its registry holds.
