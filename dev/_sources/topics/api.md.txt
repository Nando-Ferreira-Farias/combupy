---
description: combupy's HTTP API - serving a project, its routes, as_of and tz, formats, paging, streaming, the point cap, errors, calls from browsers, and adding a project's own routes in urls.py.
---

# The HTTP API

combupy serves a project's registry and time series over HTTP, so that dashboards, other services,
notebooks on other machines and coding agents read them as Python does, in any language. The API
only reads: data changes through `combupy apply` and the Python API, and no request can change
it. Each of its routes is a thin view over combupy's Python API, which holds every rule, so that an
answer over HTTP is the answer in Python: a difference between them is a bug.

The {doc}`tutorial </tutorial/api>` takes you through a first session with curl, and the
{doc}`HTTP reference </reference/http>` describes every route, parameter and answer.

```{warning}
In this version, the API has no authentication: whoever reaches it reads everything that the
registry and the time series hold. Serve it only on a private network, or behind a proxy that
authenticates its callers (see {doc}`/howto/deploy`).
```

## Serving a project

The API needs the `api` extra: `pip install "combupy[api]"`. It brings Starlette, the web framework
that the API is built on, the uvicorn server, a2wsgi, which runs the application under WSGI
servers, and Pydantic. A project's `pyproject.toml`, as `startproject` writes it, depends on
`combupy[api]`, so that installing the project installs them. Plain `combupy` leaves them out:
a project that doesn't serve its data may depend on it alone, and stay lean.

A project serves its data through three files of its package, which `startproject` writes, and
which {doc}`/howto/add-the-server-files` adds to a project made before combupy 0.3:

- `urls.py` lists the routes that the project serves, in `urlpatterns`: combupy's built-in routes,
  under `/api`, then the project's own. The `ROOT_URLCONF` setting names it.
- `asgi.py` holds the project's web application for an ASGI server, such as uvicorn, and `wsgi.py`
  for a WSGI server, such as gunicorn. Both build it from the project's settings, which they find
  from the folder the server runs in, as every `combupy` command does: run servers from the
  project's root. The ASGI and WSGI applications give the same answers to the same requests.

The application connects to the database on the first request, but it needs `DATABASE_URL` to
start. Each server process has a pool of connections, which the `DATABASE_POOL_SIZE`,
`DATABASE_POOL_MAX_OVERFLOW` and `DATABASE_POOL_TIMEOUT` settings size.

### The development server

`combupy runserver` serves the project for development, from its root:

```console
$ combupy runserver
Serving the project at http://127.0.0.1:8000/
OpenAPI document: http://127.0.0.1:8000/openapi.json
```

- It serves at `127.0.0.1:8000` by default, which only your machine reaches. Give another address
  as `HOST:PORT`, such as `0.0.0.0:8000` for every network interface: only that form is accepted,
  not a port alone, nor an IPv6 address.
- It serves the `application` of the project's `asgi.py`, the module `asgi` beside the
  `ROOT_URLCONF` module, as a production server does: a change to `asgi.py`, such as middleware
  around the application, is served too.
- When a Python file changes in one of the project's packages, it starts again on the changed
  code, and reads the settings anew.
- It exits with 2 for an address that isn't `HOST:PORT`, an address it can't serve at, such as one
  in use, a project without an `asgi.py`, and when `combupy[api]` is missing. Ctrl+C stops it.

It is for development only. In production, serve `asgi.py` with uvicorn, or `wsgi.py` with
gunicorn, behind a reverse proxy: {doc}`/howto/deploy` shows how.

### The OpenAPI document

Every server answers an OpenAPI 3.1 document at `/openapi.json`, which describes every route that
the project serves, the built-in routes and its own: their parameters, their request bodies, the
query model's among them, and their answers, with descriptions in the glossary's terms. Client
generators and coding agents read it to build correct requests. It is generated from the routes
themselves, and the {doc}`HTTP reference </reference/http>` from it.

## The built-in routes

Entities and series are named by their numeric ids, and the catalog's objects (entity types,
hierarchies, datasets, tickers, relations and alias schemes) by their codes. Every route reads,
with `GET`, but the query of a ticker, which sends its query as a JSON body, with `POST`:

| Route | Answers |
| --- | --- |
| `GET /api/entity-types` | The entity types |
| `GET /api/hierarchies` | The hierarchies, with their rules |
| `GET /api/datasets` | The datasets, by priority |
| `GET /api/entity-types/{code}/entities` | The entities of a type, subtypes included, at `as_of` |
| `GET /api/entities/{id}` | One entity, at `as_of` |
| `GET /api/entities/{id}/claims` | Every dataset's claims of an entity |
| `GET /api/entities/{id}/attribute-versions` | Every dataset's versions of an entity's attributes |
| `GET /api/entities/{id}/ancestors` | An entity's ancestors in a hierarchy, at `as_of` |
| `GET /api/entities/{id}/descendants` | An entity's descendants in a hierarchy, at `as_of` |
| `GET /api/hierarchies/{code}/tree` | A hierarchy's tree, at `as_of` |
| `GET /api/aliases/{scheme}/{code}` | The entity that an alias meant, at `as_of` |
| `GET /api/relations/{code}/versions` | Every dataset's versions of a relation, at `as_of` |
| `GET /api/tickers` | The tickers |
| `GET /api/tickers/{code}` | One ticker's definition |
| `GET /api/tickers/{code}/series` | A ticker's series |
| `GET /api/series/{id}/points` | One series' points |
| `POST /api/tickers/{code}/values` | The points that a query of a ticker reads |

With `TIMESERIES` off, the routes of tickers, series and points aren't served, and the OpenAPI
document leaves them out.

## Instants: `as_of` and `tz`

Every registry read looks at an as-of instant, the `as_of` parameter, which is now by default. It
is an ISO 8601 timestamp, or a plain date, which means the start of that day in the project's
`TIME_ZONE`, as in Python. A timestamp without an offset is local time in `TIME_ZONE` too.

Every instant in an answer is an ISO 8601 timestamp with the offset of `TIME_ZONE`, such as
`2018-09-06T00:00:00-03:00`. The `tz` parameter names another time zone of the IANA database, such
as `UTC`, for both: the answer's timestamps, and how the request's plain dates and timestamps
without an offset read. The ranges of points (`from` and `until`) read the same way.

In a query string, `+` means a space: write the `+` of an offset as `%2B`, as in
`as_of=2018-09-06T00:00:00%2B00:00`, or use `Z` for UTC. A parameter that reads as `2018-09-06T00:00:00 00:00`
is malformed, and its problem says to.

## The registry

The registry's routes answer what the Python API reads.

- **Entities.** The list of an entity type's entities holds those that exist at `as_of`, of the
  type or its subtypes, in id order. `key` keeps the one with that key. Each entity has its `id`,
  its key, its own type, its name, its `lifetime` (`from` and `to`, null when open), and its
  `attributes` in force at `as_of`: as an entity type's `objects` reads them, from the claims and
  versions that readers see. A `numeric` attribute is a string, which keeps every digit.
  `/api/entities/{id}` answers 404 for an entity that doesn't exist at `as_of`.
- **Claims and attribute versions.** `/claims` and `/attribute-versions` list every dataset's
  versions of an entity, as `combupy show --json` prints them: each with its dataset and priority,
  its validity period (`valid`), and `seen`, true for the version that readers see at `as_of`. A
  version leaves out the attributes it gives no value. For an entity outside its lifetime at
  `as_of`, they answer every version with none seen, where `/api/entities/{id}` answers 404.
- **Hierarchies.** `/ancestors` and `/descendants` place an entity in the `hierarchy` they name as
  it stood at `as_of`, each entity with its `depth` from the entity. With `entity_type`,
  `/ancestors` answers only the nearest ancestor of that type, or none. `/tree` gives a hierarchy's
  tree, from its roots or from `entity`, each node with its depth and its `path`, the ids from the
  root. An entity that the hierarchy doesn't place at `as_of` has no ancestors and no descendants:
  the answer is 200, with no results. Only an unknown id or code is 404.
- **Aliases.** `/api/aliases/{scheme}/{code}` answers the entity that another system's code meant
  at `as_of`, as `/api/entities/{id}` does. A code that meant no entity then answers 404, `cl.cut
  08401 meant no entity as of …`, and so does a scheme that the registry has no alias of, at any
  time: `there is no alias scheme cl.nowhere`. A code may hold a `/`, which needs no encoding:
  `/api/aliases/cl.cen/T/1`.
- **Relations.** `/api/relations/{code}/versions` lists the versions of a relation in force at
  `as_of`, from every dataset, each with its dataset's key and priority, so that the caller
  chooses between datasets, as a claim names them: its validity period (`valid`), its entities, by
  column, as keys, and its other columns. `entity` keeps the versions that name an entity, by its
  id.

## Time series

- **Tickers.** `/api/tickers` lists the tickers, ordered by code, upper case before lower case.
  `/api/tickers/{code}` gives one ticker's definition: its dimensions, its unit, its value type,
  its time axis mode, its data table and its description.
- **Series.** `/api/tickers/{code}/series` lists a ticker's series, in id order, each with its value
  for each dimension, an entity dimension's as the entity's id. Every query parameter but `cursor`
  and `limit` filters a dimension, named after it, such as `fuel=diesel&power_plant=12`: an entity
  is given by its id. A dimension the ticker lacks, or a value the dimension can't hold, is a 400.
- **One series' points.** `/api/series/{id}/points` reads a series' points over a range of
  `ref_ts`: `from` (included) and `until` (excluded, unless `until_inclusive=true`), both optional,
  in `tz`. A double-axis ticker's series takes at most one issue mode: `issue=all`, which reads
  every issue with its `issue_ts`, `known_at=INSTANT`, or `issued_at=INSTANT`. With none, it reads
  the points known at now. An issue mode on a single-axis ticker is a 422.

### Querying a ticker

`POST /api/tickers/{code}/values` reads any query of the {doc}`query model </topics/queries>`, as
`read_points` does in Python. The request splits the query in three:

- the path gives the ticker, by its code;
- the query string gives the range of `ref_ts` (`from`, `until` and `until_inclusive`) and the
  time zone (`tz`), so that one body serves any range;
- the JSON body gives the rest of the query model's JSON form: an operation for each dimension,
  the issue mode and the resampling. It leaves out `ticker`, `from`, `until`, `until_inclusive`
  and `time_zone`.

```console
$ curl -s "http://127.0.0.1:8000/api/tickers/POWERGEN/values?from=2026-01-15&until=2026-01-16&tz=UTC" -d '{"dimensions": {"power_plant": "pivot"}, "resample": {"every": "1 day", "agg": "sum"}}'
{"ticker":"POWERGEN","time_zone":"UTC","value_type":"float","names":["ref_ts","cl.plant.antuco_hydro","cl.plant.chillan_solar"],"columns":{"cl.plant.antuco_hydro":{"power_plant":"cl.plant.antuco_hydro"},"cl.plant.chillan_solar":{"power_plant":"cl.plant.chillan_solar"}},"records":[["2026-01-15T00:00:00+00:00",980.0,16.6]]}
```

The answer is the result of `read_points`: the ticker, the time zone, the type of the values,
the column `names`, the `records`, arrays in the order of `names`, and `columns`, which maps each
pivoted column back to its dimension values, and is empty when nothing is pivoted. An entity
dimension's values are keys. A `numeric` value is a string, and a float's NaN and infinities are
the strings `NaN`, `Infinity` and `-Infinity`.

The request is checked in this order, and the first check that fails gives the answer: its
parameters (400), its body, which must be JSON (400), its ticker (404), then its query (422), its
format (406) and the point cap (413). A query that is refused is one 422 problem with every reason
in `errors`:

1. first, each field that the body can't state, pointing at it, such as `/ticker`;
2. then, either the query model's errors, when it can't read the query, each pointing where it is
   in the body, with the dimensions that the body leaves out or that the ticker lacks, which their
   names alone show; or else the query's problems against the ticker's definition, as
   `QueryError` gives them in Python: a dimension left out or unknown, a reduction of values that
   aren't numbers, an issue mode on a single-axis ticker, an unknown entity or hierarchy in
   `under`. A body that the query model can't read gets its other problems against the ticker
   once its own are fixed.

```json
{
  "type": "about:blank",
  "title": "Unprocessable Content",
  "status": 422,
  "detail": "the query of POWERGEN is refused",
  "errors": [
    {"detail": "ticker: the path gives the ticker, so the body can't state it", "pointer": "/ticker"},
    {"detail": "every dimension needs an operation, and the dimension power_plant has none"},
    {"detail": "POWERGEN has no dimension plant"}
  ]
}
```

## Formats

Every route answers JSON. The routes of points, the query of a ticker and one series' points, also
answer CSV, Arrow and Parquet, which move large series into other tools efficiently:

- the `format` parameter chooses one: `json`, `csv`, `arrow` or `parquet`;
- else the `Accept` header chooses by media type (`application/json`, `text/csv`,
  `application/vnd.apache.arrow.stream` or `application/vnd.apache.parquet`): the one of the
  highest quality (`q`), then the one named most precisely, then the one named first;
- else, the answer is JSON.

The parameter wins over the header. Arrow and Parquet need pyarrow, which the `arrow` extra
installs: `pip install "combupy[arrow]"`. Without it, the `Accept` header chooses among the other
formats. A format that can't be answered is 406, with one of these details:

- `the format 'xml' isn't supported: ask for json, csv, arrow or parquet`;
- `the Accept header asks for no supported media type: ask for application/json, text/csv,
  application/vnd.apache.arrow.stream or application/vnd.apache.parquet`;
- `the arrow format needs pyarrow, which is missing: install combupy[arrow]`.

Every other route answers JSON alone: `format=json`, or an `Accept` header that accepts
`application/json`, is answered, and any other format is 406, naming `json` or
`application/json`, once the request's other problems have been answered. The `format` parameter
is given once: twice is a 400.

Each format holds the same records:

- **CSV** is `text/csv; charset=utf-8`: a row of the names, then a row for each record. A value
  is written as JSON writes it, every digit of a `numeric` value kept, but a boolean is `true` or
  `false`, and no value is an empty field, which is written as an empty text value is. The
  `Combupy-Columns` header holds the `columns` map, as JSON: `{}` when nothing is pivoted. A wide
  pivot makes the header large, tens of kilobytes for a thousand columns, more than some proxies
  and HTTP clients take by default (see {doc}`/howto/deploy`); Arrow and Parquet carry the map in
  their metadata instead.
- **Arrow** is an IPC stream, with a record batch for each 1,000 records, and **Parquet** a file,
  with row groups of 100,000 records. Both have a column for each name: a dimension's holds text,
  `ref_ts` and `issue_ts` are timestamps in microseconds in the query's time zone, and the values'
  column has the type of the values: `float64`, `int64`, `bool`, or `string` for `text` and for
  `numeric`. The schema's metadata holds the `columns` map, as JSON, under `columns`.

A `numeric` value is text in Arrow and Parquet, written as JSON writes it, so that every format
holds every value whole: each digit, and `NaN`, `Infinity` and `-Infinity`, which no decimal type
of Arrow can hold. Cast the column to compute with it. A cast to a decimal type keeps the digits
that the type has room for, and fails on a value that it can't hold, such as NaN, rather than lose
it; a cast to `float64` reads every value, rounded to a float:

```python
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

table = pq.read_table("points.parquet")  # An answer in Parquet, saved to a file.
values = pc.cast(table["value"], pa.decimal128(38, 18))
```

polars casts the same way: `pl.col("value").cast(pl.Decimal(38, 18))`.

pandas and polars read Parquet and CSV from a URL:

```python
import pandas as pd

points = pd.read_parquet("http://127.0.0.1:8000/api/series/2/points?format=parquet")
```

## Lists and paging

A list answers a page: its `results`, and `next`, the URL of the next page, or null on the last.
Walking `next` to the end gives every result once.

- `limit` is the most results a page holds: 100 by default, the `API_PAGE_LIMIT` setting, and at
  most 1,000, `API_MAX_PAGE_LIMIT`.
- `cursor`, which `next` holds, is where the next page starts. It is opaque: take it from `next`,
  never write it. Entities and series are paged by id, and their cursors hold an id; tickers are
  paged by code, and relation versions by their entities' keys and their dataset, and those
  cursors hold keys.
- When the first request leaves `as_of` out, `next` gives the instant it read at, so that every
  page reads the registry at the same instant.

The catalog's lists, an entity's claims and attribute versions, and the answers of hierarchies
aren't paged: their `next` is always null.

## Streaming and the point cap

Points are streamed: the server sends them as the database reads them, 1,000 records at a time,
without a `Content-Length`, so that a large answer starts arriving at once and never sits whole in
the server's memory. The read runs in one snapshot of the database, so that every part of the
answer agrees. `read_batches` reads a query this way in Python, and `count_points` counts its rows
(see {doc}`queries`).

Before the answer starts, one statement counts the rows that the query reads. A query that reads
more rows than the **point cap**, the `API_MAX_POINTS` setting, a million by default, is refused,
before any point is sent, with a 413:

```text
the query of POWERGEN reads 1500000 rows, more than the 1000000 a response may hold (API_MAX_POINTS): narrow its range, or resample it
```

The detail ends with what the route can do to read fewer rows: the values route's says to narrow
the range or resample, and a series' points' only to narrow the range, since they can't be
resampled. The cap counts rows, not values: a row of the wide format counts as one, however many
columns it has.

Every check runs before the answer starts, since an error can't become a problem once it has. An
error after that, such as the database going away, cuts the answer short, and the caller's HTTP
client reports it as incomplete. Each answer of points holds a connection from the pool until it
ends, and takes it before it starts: when every connection stays in use, the answer is a 503.

## Errors

Every error is answered as a problem details object (RFC 9457), with the media type
`application/problem+json`: its `type` (`about:blank`), its `title` (the status's phrase), its
`status`, its `detail`, and `errors`, each problem with the request, so that a caller can fix every
one at once. A problem with a parameter names it in `parameter`, and one with the body points at
where it is in `pointer`, a JSON Pointer:

```json
{
  "type": "about:blank",
  "title": "Bad Request",
  "status": 400,
  "detail": "the parameters tz and id are malformed",
  "errors": [
    {"detail": "tz: 'Mars/Base' is not a known time zone", "parameter": "tz"},
    {"detail": "id: 'x' is not an entity id, which is a whole number", "parameter": "id"}
  ]
}
```

The status says what went wrong:

- 400 Bad Request: a malformed parameter, a missing one that the route needs (`hierarchy: no value
  is given, and the route needs one`), one given more than once, a series filter given twice
  included, or a body that isn't JSON;
- 404 Not Found: an unknown id or code, or a path that no route matches;
- 405 Method Not Allowed: a method that the route doesn't answer, with the `Allow` header;
- 406 Not Acceptable: a format that can't be answered;
- 413 Content Too Large: points over the point cap;
- 422 Unprocessable Content: a query that its ticker refuses;
- 500 Internal Server Error: an unexpected error;
- 503 Service Unavailable: every connection to the database stayed in use for
  `DATABASE_POOL_TIMEOUT` seconds: try again later.

Read the status rather than the `title`: a status's phrase is Python's, which changes between
versions, such as `Unprocessable Entity` before Python 3.13.

An unexpected error's answer says only that an internal error happened, and the server logs the
error with its traceback on the `combupy.web` logger, which writes to the standard error unless
logging is configured. With the `DEBUG` setting on, the answer also shows the exception and its
traceback, in `exception` and `traceback`. They tell any caller about the server's code: turn
`DEBUG` on only to develop, never in production.

## Calls from browsers

A web page on another origin, such as a dashboard, may call the API from a browser only when the
`CORS_ALLOWED_ORIGINS` setting lists its origin, as `scheme://host[:port]` in lower case, such as
`https://dashboard.example.com`. The list is empty by default, and it never takes `*`: name each
origin. Such a page may send `GET` and `POST` requests, and read the headers that the OpenAPI
document lists, such as `Combupy-Columns`.

## A project's own routes

A project serves its own routes next to the built-in ones, as a Django project does, by adding
them to `urlpatterns` in its `urls.py`. `route` declares a route, and `include` puts a list of
routes under a prefix, as it does the built-in routes, which may sit under any prefix of the
project's choice:

```python
from decimal import Decimal

from starlette.requests import Request
from starlette.responses import Response

from combupy.web.api import api_routes
from combupy.web.parameters import AsOfParameters
from combupy.web.responses import ResponseModel, json_response
from combupy.web.routing import include, route
from grid.models import PowerPlant


class Capacity(ResponseModel):
    """The power plants' total capacity at an as-of instant."""

    plants: int
    """How many power plants exist then."""
    capacity_mw: Decimal
    """Their total capacity, in MW."""


def capacity(request: Request) -> Response:
    """The total capacity of the power plants that exist at `as_of`."""
    parameters = AsOfParameters.from_request(request)
    plants = list(PowerPlant.objects.as_of(parameters.as_of))
    total = sum((plant.capacity_mw or 0 for plant in plants), Decimal(0))
    answer = Capacity(plants=len(plants), capacity_mw=total)
    return json_response(answer, time_zone=parameters.time_zone)


urlpatterns = [
    include("/api", api_routes()),
    route("/capacity", capacity, parameters=AsOfParameters, response_model=Capacity),
]
```

`GET /capacity?as_of=2019-01-01` then answers `{"plants":2,"capacity_mw":"323"}`.

- A view takes the request, and answers a model of its response model, which becomes JSON, with
  instants in `TIME_ZONE`, or any Starlette response. `json_response` answers a model with its
  instants in another time zone, such as the `tz` parameter's.
- A view reads through the Python API: entity types' and hierarchies' `objects`, and
  `combupy.timeseries`. A sync view runs in a thread, so that its database work never holds up the
  server. An async view runs its database work with Starlette's `run_in_threadpool`.
- The parameters model, a subclass of `combupy.web.parameters.Parameters` such as
  `AsOfParameters`, reads the path and query parameters: `from_request` answers 400, naming each
  malformed or missing one. The `combupy.web.paging` models page a list as the built-in routes do.
- A view answers an error by raising `combupy.web.problems.ProblemError` with its status and its
  problems: it becomes a problem as the built-in routes' do.
- The OpenAPI document describes the route: the view's docstring describes it, and the models'
  and their fields' docstrings describe its parameters and its answer. A route that reads a JSON
  body declares its model with `request_model`. The models only describe the route: the view
  checks its own body, which only an async view can read.

Since these reads are the Python API's, a project's routes follow the same rules as the built-in
ones. The Python API has reads by code and by id for such views: `combupy.query.entities(code)`,
`combupy.query.entity(id)`, `combupy.query.by_alias`, `combupy.hierarchies.hierarchy(code)`,
`combupy.relations.relation(code)`, and `combupy.timeseries.series_of` and `query_series` (see the
{doc}`Python API reference </reference/api>`).
