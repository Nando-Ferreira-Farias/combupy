---
description: Part 6 of the tutorial - serve the project with `combupy runserver`, and read its registry and time series over HTTP with curl, as any program can.
---

# Part 6: Serving the registry over HTTP

So far you have read the registry and its time series from Python, next to the database.
Dashboards, other services and colleagues working in other languages need them too. In this last
part, you serve the project over combupy's HTTP API, and read it with curl, as any program that
speaks HTTP can.

The API only reads: data still changes through `combupy apply` and the Python API. In this version
it has no authentication, so serve it only on a private network, or behind a proxy that
authenticates its callers.

## Installing the API

The HTTP API comes with the `api` extra: install it with `pip install "combupy[api]"`. It brings
Starlette, the web framework that the API is built on, the uvicorn server, a2wsgi, for WSGI
servers, and Pydantic, which checks requests and describes answers. Plain `combupy` leaves them
out, so that a project that doesn't serve its data stays lean, and `combupy runserver` stops,
naming the extra, when it is missing.

The project's `pyproject.toml`, which `startproject` wrote, depends on plain `combupy`. When you
deploy the project to serve its data, make that dependency `combupy[api]`, so that installing the
project installs the server too.

## The project's routes

`startproject` wrote three files for the API in the project's package:

- `grid/urls.py` lists the routes that the project serves, in `urlpatterns`: combupy's built-in
  routes, which it includes under `/api/`, then any route of the project's own. The `ROOT_URLCONF`
  setting names it.
- `grid/asgi.py` and `grid/wsgi.py` hold the project's web application, for an ASGI server, such
  as uvicorn, or a WSGI server, such as gunicorn, to serve the project in production.

The built-in routes read the registry and the time series through the Python API, so that an
answer over HTTP is the answer in Python.

## Starting the development server

`combupy runserver` serves the project for development. Run it in the project's root:

```console
$ combupy runserver
Serving the project at http://127.0.0.1:8000/
OpenAPI document: http://127.0.0.1:8000/openapi.json
INFO:     Will watch for changes in these directories: [...]
INFO:     Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)
...
```

It serves at `127.0.0.1:8000`, which only your machine reaches, and starts again when the
project's code changes. The OpenAPI document at `/openapi.json` describes every route, with its
parameters and its answers, for client generators and coding agents. The server is for
development: {doc}`/howto/deploy` shows how to serve a project in production.

Leave the server running, and open another terminal for the rest of this part.

## Reading the registry

In the other terminal, find the power plant Chillán Solar by its key. `curl -s` prints the answer
without a progress meter:

```console
$ curl -s "http://127.0.0.1:8000/api/entity-types/power_plant/entities?key=cl.plant.chillan_solar"
{
  "results": [
    {
      "id": 4,
      "key": "cl.plant.chillan_solar",
      "type": "power_plant",
      "name": "Chillán Solar",
      "lifetime": {"from": "2016-04-01T00:00:00-03:00", "to": null},
      "attributes": {"capacity_mw": "9", "technology": "solar"}
    }
  ],
  "next": null
}
```

The API answers JSON on one line: this page indents it to read.

- The route reads the power plants that exist now, as `PowerPlant.objects` does in Python, each
  with its name and its attributes in force, from the dataset with the highest priority.
- A list answers a page of `results`. `next` is the URL of the next page, and null on the last.
- Each entity has a numeric `id`, which names it in the other routes.
- Instants are ISO 8601 timestamps with the offset of `TIME_ZONE`, and a `numeric` attribute is a
  string, which keeps every digit.

`as_of` reads the registry as of another instant: a plain date, which means the start of that day
in `TIME_ZONE`, or an ISO timestamp. In 2019, the plant's capacity was 3 MW:

```console
$ curl -s "http://127.0.0.1:8000/api/entities/4?as_of=2019-01-01"
{
  "id": 4,
  "key": "cl.plant.chillan_solar",
  "type": "power_plant",
  "name": "Chillán Solar",
  "lifetime": {"from": "2016-04-01T00:00:00-03:00", "to": null},
  "attributes": {"capacity_mw": "3", "technology": "solar"}
}
```

The hierarchy routes place an entity in a hierarchy as it stood at the instant. Ask for the
plant's ancestor of the `region` type, now and as of 1 January 2018:

```console
$ curl -s "http://127.0.0.1:8000/api/entities/4/ancestors?hierarchy=geo_admin&entity_type=region"
{
  "results": [
    {"id": 6, "key": "cl.region.nuble", "type": "region", "name": "Ñuble", "depth": 2}
  ],
  "next": null
}
$ curl -s "http://127.0.0.1:8000/api/entities/4/ancestors?hierarchy=geo_admin&entity_type=region&as_of=2018-01-01"
{
  "results": [
    {"id": 5, "key": "cl.region.biobio", "type": "region", "name": "Biobío", "depth": 2}
  ],
  "next": null
}
```

## Querying time series

`POST /api/tickers/POWERGEN/values` reads a query of the ticker's points. The query string gives
the range of `ref_ts`, and the body the rest of the query, in the query model's JSON form: an
operation for each dimension, and here a resampling. These are the daily totals that `daily` read
in the last part:

```console
$ curl -s "http://127.0.0.1:8000/api/tickers/POWERGEN/values?from=2026-01-15&until=2026-01-16" -d '{"dimensions": {"power_plant": "keep"}, "resample": {"every": "1 day", "agg": "sum"}}'
{
  "ticker": "POWERGEN",
  "time_zone": "America/Santiago",
  "value_type": "float",
  "names": ["power_plant", "ref_ts", "value"],
  "columns": {},
  "records": [
    ["cl.plant.antuco_hydro", "2026-01-15T00:00:00-03:00", 980.0],
    ["cl.plant.chillan_solar", "2026-01-15T00:00:00-03:00", 16.6]
  ]
}
```

`-d` sends the body in a `POST` request. The body leaves out the query's `ticker`, `from`, `until`
and `time_zone`, which the path and the query string give, so that one body serves any range.

A series has a numeric id too. List the series of `POWERGEN` whose `power_plant` is Chillán Solar,
by the plant's id:

```console
$ curl -s "http://127.0.0.1:8000/api/tickers/POWERGEN/series?power_plant=4"
{
  "results": [
    {"id": 2, "ticker": "POWERGEN", "dimensions": {"power_plant": 4}}
  ],
  "next": null
}
```

Then read the series' points. They come in JSON, CSV, Arrow or Parquet, as the `format` parameter
asks, here as CSV:

```console
$ curl -s "http://127.0.0.1:8000/api/series/2/points?from=2026-01-15&until=2026-01-16&format=csv"
power_plant,ref_ts,value
cl.plant.chillan_solar,2026-01-15T10:00:00-03:00,2.1
cl.plant.chillan_solar,2026-01-15T11:00:00-03:00,4.5
cl.plant.chillan_solar,2026-01-15T12:00:00-03:00,5.2
cl.plant.chillan_solar,2026-01-15T13:00:00-03:00,4.8
```

Arrow and Parquet need the `arrow` extra too, `pip install "combupy[arrow]"`. The points are
streamed as the database reads them, and a query that would read more rows than the point cap, a
million unless the `API_MAX_POINTS` setting says otherwise, is refused before any is sent.

## Errors

The API answers an error as a problem details object: JSON with the HTTP status, what went wrong
(`detail`), and each problem in `errors`. The Ñuble region didn't exist on 1 January 2018:

```console
$ curl -s "http://127.0.0.1:8000/api/entities/6?as_of=2018-01-01"
{
  "type": "about:blank",
  "title": "Not Found",
  "status": 404,
  "detail": "no region entity matches id=6 as of 2018-01-01T00:00:00-03:00",
  "errors": [{"detail": "no region entity matches id=6 as of 2018-01-01T00:00:00-03:00"}]
}
```

When you are done, stop the server with Ctrl+C in its terminal.

## What's next

You have been through the whole loop: a catalog, its migrations, a dataset, its plan, reads as of
an instant, time series on the registry's entities, and the HTTP API that serves them. From here:

- the {doc}`topic guides </topics/index>` explain each part in depth: how several datasets share
  an entity and which one readers see, how a sync plans its changes, every file of the data
  contract, tickers and their points, every part of a query, and the HTTP API;
- the {doc}`how-to guides </howto/index>` change this project: correcting a source with a
  curated dataset, splitting an entity type into subtypes, inserting a level in a hierarchy,
  loading forecasts, recording revisions, adding a dimension to a ticker, sharing a data table
  between tickers, adding the server files to an older project, and deploying the HTTP API;
- the {doc}`reference </reference/index>` describes every command, setting, file and class, the
  query model's JSON shape, and every route of the HTTP API.
