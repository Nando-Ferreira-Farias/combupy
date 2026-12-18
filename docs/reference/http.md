---
description: Every route of combupy's HTTP API, with its parameters, request body and answers, and every schema they use, generated from the OpenAPI document.
---

# HTTP API

This page lists the routes of combupy's HTTP API as a new project serves them: combupy's built-in
routes under `/api/`, with `TIMESERIES` on. With `TIMESERIES` off, the routes of tickers, series
and points aren't served. A project serves the built-in routes under the prefix its `urls.py`
gives them, and its own routes beside them. The {doc}`HTTP API topic guide </topics/api>`
explains how the routes work, with examples.

Every route answers JSON, and the routes of points also answer CSV, Arrow or Parquet. Every route
answers an error as a problem details object, [`Problem`](#http-schema-problem), with the status
that says what went wrong:

- 400 Bad Request for a malformed parameter, or a body that isn't JSON;
- 404 Not Found for an unknown id or code, or a path no route matches;
- 405 Method Not Allowed for a method the route doesn't answer;
- 406 Not Acceptable for a format the route can't answer in;
- 413 Content Too Large for points over the point cap, `API_MAX_POINTS`;
- 422 Unprocessable Content for a query the ticker refuses;
- 500 Internal Server Error for an unexpected error;
- 503 Service Unavailable when every connection to the database stays in use.

A server answers the OpenAPI document itself at `/openapi.json`, from which this page is
generated.

## The catalog

```{combupy-http-operations}
GET /api/entity-types
GET /api/hierarchies
GET /api/datasets
```

## Entities

```{combupy-http-operations}
GET /api/entity-types/{code}/entities
GET /api/entities/{id}
GET /api/entities/{id}/claims
GET /api/entities/{id}/attribute-versions
```

## Hierarchies

```{combupy-http-operations}
GET /api/entities/{id}/ancestors
GET /api/entities/{id}/descendants
GET /api/hierarchies/{code}/tree
```

## Aliases and relations

```{combupy-http-operations}
GET /api/aliases/{scheme}/{code}
GET /api/relations/{code}/versions
```

## Time series

```{combupy-http-operations}
GET /api/tickers
GET /api/tickers/{code}
GET /api/tickers/{code}/series
GET /api/series/{id}/points
POST /api/tickers/{code}/values
```

## Schemas

The schemas of the request bodies and the answers, by name. A field left out of an object takes
its default.

```{combupy-http-schemas}
```
