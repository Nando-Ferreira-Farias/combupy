# The query model

The examples read the tickers of the combupy-timeseries skill's examples: FPOWERGEN (single axis,
dimensions `power_plant`, `fuel` and `scenario`) and FSOLARFC (double axis, dimension
`power_plant`).

## Fields

| JSON field | Holds | Left out | Python |
| --- | --- | --- | --- |
| `ticker` | the ticker's code | required | `query("FPOWERGEN")` |
| `from` | the first `ref_ts` read, included | no lower bound | `.range(from_, until)` |
| `until` | the `ref_ts` read until, excluded | no upper bound | `.range(from_, until)` |
| `until_inclusive` | `true` reads `until` too | `false` | `.range(..., until_inclusive=True)` |
| `time_zone` | the IANA time zone of the query's plain dates and naive timestamps, and of the result's `ref_ts` and `issue_ts` | TIME_ZONE | `query(..., time_zone="America/Santiago")` |
| `dimensions` | one operation per dimension, by its name | every dimension needs one | `.filter`, `.keep`, `.reduce`, `.pivot`, `.under` |
| `issue` | the issue mode, on a double-axis ticker | known at now | `.known_at`, `.issued_at`, `.all_issues` |
| `resample` | the buckets of `ref_ts` | each `ref_ts` its own | `.resample(every, aggregation)` |

An instant is an ISO timestamp or a plain date. Each builder method returns a new builder and
checks the query at once; a dimension's later operation replaces its earlier one.

## Operations

Each operation has an object form, named by its key, and the model always holds that form:
`{"filter": ["diesel"]}`, `{"keep": {}}`, `{"reduce": "sum"}` and `{"pivot": {}}`. The skill's
shorter forms stand for these: a value or a list of values is a filter, and the words `keep` and
`pivot` are the operation over every value. `include` and `exclude` sit inside keep's and pivot's
object, and beside `reduce`: `{"keep": {"include": ["diesel"]}}`,
`{"reduce": "mean", "exclude": "coal"}`.

## Under

An entity dimension's object form may carry `under`, which selects the entities below `entity` in
the tree of `hierarchy` at `as_of`, before the operation applies to them:

```json
{
  "ticker": "FPOWERGEN",
  "dimensions": {
    "power_plant": {
      "keep": {},
      "under": {"entity": "cl.region.nuble", "hierarchy": "geo_admin", "as_of": "2019-06-01"}
    },
    "fuel": "solar",
    "scenario": "avg"
  }
}
```

- `entity` is a key or an id, and is not one of the entities selected. `hierarchy` is the
  hierarchy's code. `as_of` left out is now; a plain date is local midnight in the query's time
  zone.
- The tree is the one the hierarchy's reads give at `as_of`: each child's edge from the dataset
  that ranks first.
- The short forms carry no selector: write the object form, such as
  `{"pivot": {}, "under": {"entity": "cl.region.nuble", "hierarchy": "geo_admin"}}`.
- In Python, `.under("power_plant", "cl.region.nuble", "geo_admin", as_of="2019-06-01")` comes
  after the dimension's operation, and stays when that operation is replaced.

## Issue modes

On a double-axis ticker, `issue` picks which issues each `ref_ts` reads. A single-axis ticker
refuses every issue mode.

| `issue` | Python | Reads |
| --- | --- | --- |
| `{"known_at": "2026-01-01T12:00"}` | `.known_at("2026-01-01T12:00")` | for each series and `ref_ts`, the point with the latest `issue_ts` at or before the instant: the forecast current then |
| left out, or `"known_at"` | `.known_at()` | the same at now, by the database's clock: the latest forecast |
| `{"at": "2026-01-02T06:00"}` | `.issued_at("2026-01-02T06:00")` | only the points issued at that instant: one forecast run |
| `"all"` | `.all_issues()` | every issue, with `issue_ts` as a column |

With `all`, reduce, resample and pivot work issue by issue. Every issue of Ñuble Solar's forecast:

```json
{
  "ticker": "FSOLARFC",
  "dimensions": {"power_plant": "cl.plant.nuble_solar"},
  "issue": "all"
}
```

## Resample

`{"every": "1 day", "agg": "sum"}` aggregates the points of each bucket of `ref_ts` into one, at
the bucket's start, with the aggregations reduce takes.

- `every` is a number of `minutes`, `hours`, `days`, `weeks`, `months` or `years`, such as
  `15 minutes` or `1 hour 30 minutes`. Months and years don't mix with the smaller units, and ISO
  8601 durations are refused.
- Buckets follow the local calendar of the query's time zone. A day starts at local midnight, so
  across a DST change a day holds 23 or 25 hours, and a day whose midnight doesn't exist starts at
  01:00. Weeks start on Mondays, months on the 1st.
- Only a ticker of numbers is resampled.

## Results

`read_points(query)` and `built.read()` give a `QueryResult`: its column names `names`, its
`records`, `.rows()` (a dict per row), `.to_pandas()` and `.to_polars()`. Its `ref_ts` and
`issue_ts` are in the query's time zone.

- Long format, when no dimension is pivoted: a column per filtered or kept dimension, in the
  ticker's order, then `ref_ts`, `issue_ts` (with `all`) and `value`. An entity dimension's column
  holds keys. Rows are ordered by the dimensions' values, then by `ref_ts`.
- Wide format, when any dimension is pivoted: the other dimensions left, `ref_ts` (and `issue_ts`),
  then a column per combination of pivoted values that has points, named by joining the values
  with `|` in the ticker's dimension order, such as `diesel|avg`. A cell with no point is None.
  `result.columns` maps each column to its values, by dimension:
  `result.columns["diesel|avg"] == {"fuel": "diesel", "scenario": "avg"}`.
- On an `int` ticker, sum, min, max and count stay whole numbers and mean is a float. A count is
  always whole: `result.value_type` is the values' type, which types a DataFrame's column even
  when it has no values.
- In Python, a local `ref_ts` in the hour repeated when the clocks go back compares unequal to the
  same instant in another zone: compare such values in UTC.
- A result too large to hold whole reads a batch at a time: `read_batches(query)` reads the same
  records in the same order, a list of them per batch, as a context manager, whose end ends the
  read. Its `names`, `columns` and `rows` (the row count) are known before the first batch.
  `count_points(query)` gives only the `rows` and the `columns`, from one statement that reads no
  points: check it against a budget before reading, as a server does with its point cap.

## Refusals

A query of the wrong shape raises `pydantic.ValidationError`, from the builder method that makes
the mistake. A query that doesn't fit its ticker raises `QueryError`, whose `problems` list every
one, such as:

- `every dimension needs an operation, and the dimension scenario has none`
- `FPOWERGEN has no dimension plant`
- `the dimension fuel holds text, so it can't be filtered by 3`
- `FPOWERGEN is a single-axis ticker, so a query of it takes no issue mode`
- an entity or a hierarchy in `under` that the registry lacks, reported only when the query reads
  no rows.

A ticker that doesn't exist raises `LookupError`. For the exact behaviour, read the docstrings:
`python -m pydoc combupy.timeseries.query_model`.
