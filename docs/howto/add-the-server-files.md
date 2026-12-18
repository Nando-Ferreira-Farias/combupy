---
description: Add `urls.py`, `asgi.py` and `wsgi.py`, and the settings that name them, to a project that combupy 0.1 or 0.2 made, so that it serves the HTTP API.
---

# Adding the server files to a project

Since combupy 0.3, `startproject` writes three files that serve a project over HTTP: `urls.py`,
which lists the project's routes, and `asgi.py` and `wsgi.py`, which hold its web application for
servers. A project that combupy 0.1 or 0.2 made lacks them, and its settings lack the setting that
names its routes. This guide adds them to the tutorial's project, `grid`, as combupy 0.2 made it.
In your own project, write the files in its package, with its name in place of `grid`.

## Installing the API

The HTTP API needs the `api` extra, which brings Starlette, the web framework that the API is built
on, the uvicorn server, a2wsgi, for WSGI servers, and Pydantic. `startproject` writes a project
that depends on `combupy[api]`, but before 0.3 it wrote one that depends on plain `combupy`. Make
the dependency `combupy[api]`, as 0.3 writes it, then install the project again, so that its
environment, and a deployment's, has the server:

```{code-block} toml
:caption: `pyproject.toml`
:emphasize-lines: 5

[project]
name = "grid"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = ["combupy[api]>=0.3"]

[tool.combupy]
settings_module = "grid.settings"
```

## Writing the routes

`urls.py` lists the routes that the project serves in `urlpatterns`. `include` puts combupy's
built-in routes under a prefix, `/api` as in a new project, and the project's own routes go after
them (see {doc}`/topics/api`):

```{code-block} python
:caption: `grid/urls.py`

"""The routes of the grid combupy project: what its web application serves.

combupy's built-in routes, which read the registry, are under `/api/`. The settings' ROOT_URLCONF
names this module.

The project's own routes go after them, each declared with `route` (see `combupy.web.routing`):
its path, its view, and the Pydantic models of the JSON body it reads and of what it answers,
which the OpenAPI document at `/openapi.json` describes. A view, sync or async, takes the request
and reads through combupy's Python API: the registry's reads, and `combupy.timeseries`. The models
only describe the route: a view that reads a body is async, and checks the body itself.
"""

from combupy.web.api import api_routes
from combupy.web.routing import include

urlpatterns = [
    include("/api", api_routes()),
    # The project's own routes go here, declared with combupy.web.routing.route, such as
    # route("/status", status, response_model=Status).
]
```

## Naming the routes in the settings

The `ROOT_URLCONF` setting names the module of the routes. Add it to the project's settings,
`grid/settings.py`, with the other settings that combupy 0.3 adds. They are written here with
their defaults, as a new project has them, so that you see what you may change: the pool of
connections to the database, `DEBUG`, `CORS_ALLOWED_ORIGINS`, the page limits and the point cap
(the {doc}`settings reference </reference/settings>` describes each):

```{code-block} python
:caption: `grid/settings.py`
:emphasize-lines: 21-26,35-53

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
TIMESERIES = True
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

## Writing the server files

`asgi.py` holds the project's web application for an ASGI server, such as uvicorn, and `wsgi.py`
for a WSGI server, such as gunicorn. Each builds it from the project's settings:

```{code-block} python
:caption: `grid/asgi.py`

"""The ASGI application of the grid combupy project, for uvicorn or any ASGI server.
It needs combupy[api]. Run the server from the project's root, where combupy finds its settings::

    uvicorn grid.asgi:application
"""

from combupy.web import get_asgi_application

application = get_asgi_application()
```

```{code-block} python
:caption: `grid/wsgi.py`

"""The WSGI application of the grid combupy project, for gunicorn or any WSGI server.
It needs combupy[api]. Run the server from the project's root, where combupy finds its settings::

    gunicorn grid.wsgi:application
"""

from combupy.web import get_wsgi_application

application = get_wsgi_application()
```

## Checking the routes

Start the development server in the project's root:

```console
$ combupy runserver
Serving the project at http://127.0.0.1:8000/
OpenAPI document: http://127.0.0.1:8000/openapi.json
...
```

Then, in another terminal, list the project's datasets:

```console
$ curl -s http://127.0.0.1:8000/api/datasets
{
  "results": [
    {
      "key": "cl.curated",
      "kind": "curated",
      "priority": 0,
      "timezone": null,
      "description": "Chile's regions, communes and power plants, curated by hand."
    }
  ],
  "next": null
}
```

Stop the server with Ctrl+C. Run `combupy skills install` too, so that the project's agent skills
learn the HTTP API. {doc}`deploy` serves the project in production.
