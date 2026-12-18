# Querying over HTTP

A combupy server answers the query model's queries over HTTP, read-only: a query sent over HTTP
and the same query read in Python give the same points. `combupy runserver` serves a project at
`http://127.0.0.1:8000` while it is developed, and the examples ask that address with curl: ask
the user for the address of any other server. A new project serves combupy's
**built-in routes** under `/api/`, and the server's OpenAPI document, at `/openapi.json`,
describes every route, parameter and answer.

## Steps

1. Read the ticker's definition: `GET /api/tickers/{code}`, as `get_ticker(code)` reads it in
   Python (see Routes for the list of tickers). Done when you know each dimension's `name` and
   `kind` (`entity` or `value`), the `value_type`, and the `time_axis_mode`.
2. Write the body: the query's JSON form, built as [SKILL.md](SKILL.md)'s steps 2, 3, 5 and 6
   build it, without `ticker`, `from`, `until`, `until_inclusive` and `time_zone`, which the path
   and the query string give. Done when the body holds `dimensions`, with one operation for each
   dimension, `issue` and `resample` if the query has them, and none of those five fields.
3. Write the query string: the `ref_ts` range as `from`, `until` and `until_inclusive=true`, as
   SKILL.md's step 4 sets it, and the query's time zone as `tz` (left out, the project's
   TIME_ZONE), which reads the range's plain dates and gives the answer's timestamps their
   offset. A query string reads `+` as a space, so a timestamp in `from` or `until` writes its
   offset's `+` as `%2B`, or UTC as `Z`. Done when the range holds exactly the `ref_ts` the task
   asks about, in the zone the answer should show.
4. Choose the format (see Formats): JSON, or CSV, Arrow or Parquet for a tool that reads them.
   Done when `format` names the format, the `Accept` header asks for its media type, or neither
   does and the answer is JSON.
5. Send it: `POST /api/tickers/{code}/values`, with the body as JSON. A status other than 200
   answers a problem: fix every item of its `errors` (see Errors), and send it again. A 200
   without records matched nothing: check the range, the filters' values and the selectors, as
   SKILL.md's step 7 does. Done when the answer is a 200 whose `names` are the columns the task
   needs, holding rows.

## Example

SKILL.md's query, over HTTP. Step 1 reads its ticker's definition:

```sh
curl 'http://127.0.0.1:8000/api/tickers/FPOWERGEN'
```

The ticker goes in the path, the range and the time zone in the query string, and the rest of the
query in the body, `query.json`:

```json
{
  "dimensions": {
    "power_plant": {
      "reduce": "sum",
      "under": {"entity": "cl.region.nuble", "hierarchy": "geo_admin"}
    },
    "fuel": {"reduce": "sum", "include": ["diesel", "fuel_oil"]},
    "scenario": "pivot"
  },
  "resample": {"every": "1 day", "agg": "sum"}
}
```

```sh
curl -H 'Content-Type: application/json' -d @query.json \
  'http://127.0.0.1:8000/api/tickers/FPOWERGEN/values?from=2026-01-01&until=2026-02-01&tz=America/Santiago'
```

The answer holds the result that `read_points(query)` gives in Python, as JSON: `ticker` (the
code), `time_zone`, `value_type`, `names`, `columns` (the pivoted columns' dimension values, as
`result.columns` holds them, and empty in the long format) and `records`, a list of rows, each in
the order of `names`.

- `ref_ts` and `issue_ts` are ISO 8601 timestamps with the offset of `tz`.
- An entity dimension's values are keys.
- A `numeric` value is a string, which keeps every digit, and a float's NaN and infinities are the
  strings `NaN`, `Infinity` and `-Infinity`. A point without a value, and a pivoted column without
  a point in the row, is null.

The same query as CSV, asked for in the `Accept` header, then as Parquet, asked for with
`format`, into a file:

```sh
curl -H 'Content-Type: application/json' -H 'Accept: text/csv' -d @query.json \
  'http://127.0.0.1:8000/api/tickers/FPOWERGEN/values?from=2026-01-01&until=2026-02-01&tz=America/Santiago'
curl -H 'Content-Type: application/json' -d @query.json -o points.parquet \
  'http://127.0.0.1:8000/api/tickers/FPOWERGEN/values?from=2026-01-01&until=2026-02-01&tz=America/Santiago&format=parquet'
```

## Routes

| Route | Answers | Python |
| --- | --- | --- |
| `GET /api/tickers` | every ticker's definition, a page at a time, in the order of their codes | `tickers()` |
| `GET /api/tickers/{code}` | one ticker's definition | `get_ticker(code)` |
| `GET /api/tickers/{code}/series` | the ticker's series, each with its `id` and its value of each of the `dimensions`, a page at a time: every query parameter but `cursor` and `limit` filters a dimension, such as `fuel=solar` | `series_of(code, values)` |
| `GET /api/series/{id}/points` | one series' points, as the values route answers them, with `from`, `until`, `until_inclusive`, `tz` and `format`; on a double-axis ticker, at most one of `known_at` (an instant), `issued_at` (an instant) and `issue` (`all`, or `known_at` for now) | `query_series(id)` |
| `POST /api/tickers/{code}/values` | the points of any query of the ticker | `read_points(query)` |

A series filter, and a series' dimensions, give an entity as its numeric id: `id` in the answer
of `GET /api/entity-types/{code}/entities` with `key`, such as `key=cl.plant.nuble_solar` for the
entity type `plant`. The values route's body names entities as the JSON form does, by key or id.

## Formats

The routes of points answer JSON by default. `format` in the query string (`json`, `csv`, `arrow`
or `parquet`) chooses another, and wins over the `Accept` header, whose media types are
`application/json`, `text/csv`, `application/vnd.apache.arrow.stream` and
`application/vnd.apache.parquet`. Each format is streamed as the points are read.

- CSV: a row of `names`, then a row for each record. A value is written as JSON writes it, a
  boolean as `true` or `false`, and no value as an empty field, as is empty text. The `columns`
  map is in the `Combupy-Columns` header, as JSON, which a pivot of many columns makes too large
  for some clients and proxies: ask for Arrow or Parquet then.
- Arrow (a stream of record batches) and Parquet: a column for each of `names`, of the type of
  its values, with the `columns` map in the schema's metadata, under `columns`. The server needs
  `combupy[arrow]` for them. A `numeric` value is text, as JSON writes it, every digit kept: cast
  its column to a decimal type to compute with it.

## Lists and the point cap

The lists, of tickers and of a ticker's series, answer a page: `results`, then `next`, the URL of
the next page, or null on the last one. `limit` sets a page's length, at most API_MAX_PAGE_LIMIT
(API_PAGE_LIMIT by default). Follow `next` until it is null: its `cursor` is opaque.

```sh
curl 'http://127.0.0.1:8000/api/tickers?limit=1'
```

The points are never paged: they come whole, or not at all. A query that reads more rows than
the **point cap**, API_MAX_POINTS (1,000,000 by default; a row of the wide format counts once), is
refused before any point is sent, with its row count and the cap in `detail`. On the values
route, narrow its range, resample it, or reduce a dimension; on a series' points, narrow its
range.

## Errors

Every error answers a problem, as `application/problem+json`: `type`, `title` (the status's
phrase), `status`, `detail` (what went wrong), and `errors`, a list of every problem at once. Each
item has its `detail`, and says where the problem is: `parameter` names a parameter of the path or
the query string, and `pointer` a place in the body, as a JSON Pointer, such as `/dimensions/fuel`,
or empty text for the whole body. An item with neither is about the request as a whole, such as
an unknown ticker or a dimension without an operation.

| Status | Means | Then |
| --- | --- | --- |
| 400 | a malformed or missing parameter, or one given twice, named in `parameter`; a body that isn't JSON; more than one issue mode for a series' points; or a series filter of a dimension the ticker lacks, or of an entity by anything but its id | fix each parameter, or the body's JSON |
| 404 | an unknown ticker, series or entity type, or a path that no route matches (an unknown entity key gives an empty page instead) | check the code or the id, and the route |
| 406 | a `format` or `Accept` that asks for no format of the route (only the routes of points answer more than JSON), or for Arrow or Parquet from a server without `combupy[arrow]` | ask for `json`, `csv`, `arrow` or `parquet` on the routes of points, `json` elsewhere: JSON or CSV from a server without `combupy[arrow]` |
| 413 | a query that reads more rows than the point cap | narrow the range, resample, or reduce |
| 422 | a query refused: a body that states a field the path or the query string gives, a body the query model can't read (with the dimensions it leaves out or names unknown; its other problems come once the model reads it), or a query unfit for the ticker, with the problems `QueryError` lists in Python ([query-model.md](query-model.md), Refusals), an issue mode on a single-axis ticker included | fix every item |
| 503 | every connection to the database is in use for longer than DATABASE_POOL_TIMEOUT | send it again later |
