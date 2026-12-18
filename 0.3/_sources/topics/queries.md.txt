---
description: How combupy reads time series - the query model, built in Python or written as JSON; ranges and time zones; filter, keep, reduce and pivot; entities under a hierarchy node; issue modes; resampling into local-time buckets; and the result's formats.
---

# Querying time series

A query reads the points of one ticker. There is one query model, the `combupy.timeseries.Query`,
which Python builds with `query(...)` and which JSON writes as text: both give the same model, and
the same result. This guide describes what a query states and how it is read. The
{doc}`query model reference </reference/query-model>` lists every field of the JSON form, and
{doc}`timeseries` describes tickers and their points.

## The example ticker

The examples read a ticker of forecasts, `GENFUEL_FC`: the hourly energy that two thermal plants
are forecast to generate, by fuel and scenario. Its dimensions are `power_plant`, an entity
dimension of power plants, then `fuel` (`diesel`, `fuel_oil` or `gas`) and `scenario` (`avg` or
`high`), two value dimensions. It has a double axis: a forecast run on the morning of 1 January
gave the next day's hours, and one that evening revised Antuco's gas.

`cl.plant.antuco_thermal` is in the commune of Antuco, in the region of Biobío, and
`cl.plant.chillan_thermal` in the commune of Chillán, which has been in the region of Ñuble since it
split from Biobío on 6 September 2018, as in the {doc}`tutorial </tutorial/index>`, whose
`TIME_ZONE`, `America/Santiago`, the examples share.

## A query

A query states:

- the ticker it reads;
- a range of `ref_ts`: `from`, included, and `until`, excluded, either left open. With
  `until_inclusive`, `until` is included too;
- its time zone, `time_zone`, `TIME_ZONE` by default: a plain date or a timestamp without a time
  zone is local to it, a plain date being midnight, and the result's `ref_ts` and `issue_ts` are in it;
- exactly one operation for every dimension of the ticker;
- optionally, an issue mode, on a double-axis ticker, and a resampling.

In Python, `query(ticker, *, time_zone=None)` starts a builder, and each of its methods returns a
new builder:

```python
from combupy.timeseries import query

gas = (
    query("GENFUEL_FC")
    .range("2026-01-02", "2026-01-03")
    .filter(power_plant="cl.plant.antuco_thermal", fuel="gas", scenario="avg")
)
gas.rows()
```

```python
[
    {
        "power_plant": "cl.plant.antuco_thermal",
        "fuel": "gas",
        "scenario": "avg",
        "ref_ts": datetime(2026, 1, 2, 0, 0, tzinfo=ZoneInfo("America/Santiago")),
        "value": 90.0,
    },
    {
        "power_plant": "cl.plant.antuco_thermal",
        "fuel": "gas",
        "scenario": "avg",
        "ref_ts": datetime(2026, 1, 2, 1, 0, tzinfo=ZoneInfo("America/Santiago")),
        "value": 95.0,
    },
]
```

The same query, as JSON:

```json
{
  "ticker": "GENFUEL_FC",
  "from": "2026-01-02",
  "until": "2026-01-03",
  "dimensions": {
    "power_plant": "cl.plant.antuco_thermal",
    "fuel": "gas",
    "scenario": "avg"
  }
}
```

`Query.model_validate_json(text)` reads it, `read_points(query)` reads a query or a builder, and a
builder's `model` is its query, which `model_dump_json(exclude_defaults=True)` writes as JSON. A
builder's `.rows()` and `.read()` read it as `read_points` does.

### One operation per dimension

Every dimension of the ticker gets exactly one operation, and a query that leaves a dimension out,
or names one the ticker lacks, is refused:

```text
combupy.timeseries.query_model.QueryError: the query of GENFUEL_FC is refused:
  every dimension needs an operation, and the dimensions fuel and scenario have none
```

So a query always says what it does with each dimension, and a dimension appended to the ticker
later never changes what a query means: the query is refused until it says what to do with the new
one. In the builder, a later operation on a dimension replaces the earlier one.

## The operations

Each operation says what becomes of a dimension in the result.

| Operation | The dimension in the result | Python | JSON |
| --- | --- | --- | --- |
| filter | only the values given, as a column | `.filter(fuel=["diesel", "gas"])` | `["diesel", "gas"]` |
| keep | every value, each as its own rows | `.keep("fuel")` | `"keep"` |
| reduce | gone: the points that differ only by it are aggregated into one | `.reduce("sum", "fuel")` | `{"reduce": "sum"}` |
| pivot | each value a column, in the wide format | `.pivot("scenario")` | `"pivot"` |

An entity dimension's values are entities, given by key, or by id as an integer; the builder also
takes an entity object. The result gives them as keys. A filter by a key the registry doesn't have
selects nothing. A value dimension's values are text, and a number for one is refused: "the
dimension fuel holds text, so it can't be filtered by 3".

### filter

A filter keeps the points whose value of the dimension is one of those given: a value, or a list of
them. The dimension stays as a column.

### keep

Keep reads every value of the dimension, each as its own rows:

```python
by_fuel = (
    query("GENFUEL_FC")
    .range("2026-01-02", "2026-01-03")
    .filter(power_plant="cl.plant.antuco_thermal", scenario="avg")
    .keep("fuel")
)
```

| power_plant | fuel | scenario | ref_ts | value |
| --- | --- | --- | --- | --- |
| cl.plant.antuco_thermal | diesel | avg | 2026-01-02 00:00 | 10.0 |
| cl.plant.antuco_thermal | diesel | avg | 2026-01-02 01:00 | 12.0 |
| cl.plant.antuco_thermal | fuel_oil | avg | 2026-01-02 00:00 | 20.0 |
| cl.plant.antuco_thermal | fuel_oil | avg | 2026-01-02 01:00 | 22.0 |
| cl.plant.antuco_thermal | gas | avg | 2026-01-02 00:00 | 90.0 |
| cl.plant.antuco_thermal | gas | avg | 2026-01-02 01:00 | 95.0 |

### reduce

Reduce aggregates away the dimension: the points that differ only by their value of it become one,
with `sum`, `mean`, `min`, `max` or `count`. The total of both plants' liquid fuels, by fuel:

```python
liquid_fuels = (
    query("GENFUEL_FC")
    .range("2026-01-02", "2026-01-03")
    .reduce("sum", "power_plant")
    .keep("fuel", exclude="gas")
    .filter(scenario="avg")
)
```

| fuel | scenario | ref_ts | value |
| --- | --- | --- | --- |
| diesel | avg | 2026-01-02 00:00 | 15.0 |
| diesel | avg | 2026-01-02 01:00 | 18.0 |
| fuel_oil | avg | 2026-01-02 00:00 | 28.0 |
| fuel_oil | avg | 2026-01-02 01:00 | 31.0 |

- Only a ticker of numbers, `float`, `int` or `numeric`, is reduced: "the dimension site can't be
  reduced, since STATUS holds text values, not numbers", for a ticker `STATUS` of text.
- NULL points are skipped. A group of only NULL points gives NULL, `count` included.
- `sum`, `min` and `max` keep the ticker's value type, `mean` gives a float, or a decimal on a
  `numeric` ticker, and `count` an integer.
- Several reduced dimensions that share an aggregation are reduced in one step, over all their
  points: `.reduce("mean", "power_plant", "fuel")` averages every plant's points of every fuel, and
  `count` counts the points. Dimensions reduced with different aggregations are reduced one at a
  time, in the ticker's dimension order: `.reduce("max", "power_plant").reduce("sum", "fuel")`
  takes the largest plant of each fuel, then sums those.

### pivot

Pivot turns each value of the dimension into a column of the result, which is then in the wide
format:

```python
by_scenario = (
    query("GENFUEL_FC")
    .range("2026-01-02", "2026-01-03")
    .filter(power_plant="cl.plant.antuco_thermal", fuel="gas")
    .pivot("scenario")
)
```

| power_plant | fuel | ref_ts | avg | high |
| --- | --- | --- | --- | --- |
| cl.plant.antuco_thermal | gas | 2026-01-02 00:00 | 90.0 | 105.0 |
| cl.plant.antuco_thermal | gas | 2026-01-02 01:00 | 95.0 | 115.0 |

- With several pivoted dimensions, each column is a combination of their values, joined by `|` in
  the order of the ticker's dimensions: `diesel|avg`, `diesel|high`, `fuel_oil|avg` and so on.
- The pivoted columns come after the other columns, sorted by their values. A row has a column for
  every combination that any row has, and None where it has no point.
- The result's `columns` maps each pivoted column to its values, so that a program never splits a
  name on `|`: `{"diesel|avg": {"fuel": "diesel", "scenario": "avg"}, ...}`.
- A query whose pivoted columns would clash, with another column or with each other, is refused:
  "pivoting gives more than one column scenario", for a fuel named `scenario`, say, or two values
  holding `|` that join alike.

### Some values only

keep, reduce and pivot apply to every value of the dimension, or to only those that `include`
gives, or to all but those that `exclude` gives; the points of the other values are left out.
`include` and `exclude` take one value or a list, never both, and a list is never empty. In JSON,
reduce takes them beside its aggregation, and keep and pivot inside their object:

```json
{
  "power_plant": {"keep": {"exclude": "cl.plant.chillan_thermal"}},
  "fuel": {"reduce": "sum", "include": ["diesel", "fuel_oil"]},
  "scenario": {"pivot": {"include": "avg"}}
}
```

### Short forms

The JSON form has short forms for the common operations: a value, or a list of values, is a filter,
and the words `"keep"` and `"pivot"` keep and pivot every value. So `"keep"` and `"pivot"` never
filter: a filter by a value named `keep` is written `["keep"]`, or `{"filter": "keep"}`. The
builder's `.filter(fuel="keep")` writes the object form, and filters. The
{doc}`query model reference </reference/query-model>` lists every short form with its object form.

## Entities under a hierarchy node

An operation on an entity dimension may apply only to the entities below a node of a hierarchy,
such as every plant in a region. In JSON, `under` sits beside the operation:

```json
{
  "power_plant": {
    "reduce": "sum",
    "under": {"entity": "cl.region.biobio", "hierarchy": "geo_admin", "as_of": "2018-01-01"}
  },
  "fuel": "gas",
  "scenario": "avg"
}
```

In Python, `.under(name, entity, hierarchy, *, as_of=None)` adds it to the dimension's operation:

```python
biobio_2018 = (
    query("GENFUEL_FC")
    .range("2026-01-02", "2026-01-03")
    .reduce("sum", "power_plant")
    .under("power_plant", "cl.region.biobio", "geo_admin", as_of="2018-01-01")
    .filter(fuel="gas", scenario="avg")
)
```

- The entities are those strictly below `entity`, at any depth: `entity` itself is not one of them.
- `as_of` is the instant of the hierarchy's tree, now by the database's clock unless it is given.
  Read now, Biobío holds Antuco's plant only, and the gas forecast sums to 90.0 at midnight; read
  as of 2018, before Ñuble split from it, Biobío holds both plants, which sum to 140.0. The
  points themselves are those of the query's range either way.
- `entity` is a key or an id, and `hierarchy` a hierarchy's code, or its class in Python.
- `under` works with every operation: with keep, the plants under the region each stay as rows.
- In the builder, the dimension needs its operation first, and keeps its `under` when the operation
  is replaced: `.under` on a dimension with no operation raises `ValueError`. The short forms
  `"keep"` and `"pivot"` can't hold `under`: write `{"keep": {}, "under": ...}`.
- `under` on a value dimension is refused: "the dimension fuel holds text, so it can't select the
  entities under cl.region.nuble".
- A hierarchy that the catalog doesn't have is refused with the query's other problems, before it
  runs: "the dimension power_plant can't select the entities in the hierarchy geo_admn, since there
  is no such hierarchy".
- An entity that the registry doesn't have selects nothing. When a query reads no rows, it looks
  for the entities its selectors name, and then refuses the query: "the dimension power_plant can't
  select the entities under cl.region.nope, since there is no such entity".

## Issue modes

A double-axis ticker has a value per `issue_ts` of each `ref_ts`, and a query's issue mode says
which it reads:

| Issue mode | Reads | Python | JSON `issue` |
| --- | --- | --- | --- |
| known at an instant | for each series and `ref_ts`, the point with the latest `issue_ts` at or before the instant | `.known_at("2026-01-01T12:00")` | `{"known_at": "2026-01-01T12:00"}` |
| known at now | the same at now, by the database's clock: the latest figures | `.known_at()` | `"known_at"` |
| at an instant | only the points issued at exactly that instant, such as one forecast run | `.issued_at("2026-01-01T20:00")` | `{"at": "2026-01-01T20:00"}` |
| all | every point, with `issue_ts` as a column | `.all_issues()` | `"all"` |

A query of a double-axis ticker that states none reads known at now. So
`GENFUEL_FC` reads Antuco's gas at midnight as 90.0, from the evening run, and as 100.0 known at
noon on 1 January, before that run. With `all`, the result has an `issue_ts` column between
`ref_ts` and the values, in both formats, and its rows are ordered by `issue_ts` within each
`ref_ts`:

| power_plant | fuel | scenario | ref_ts | issue_ts | value |
| --- | --- | --- | --- | --- | --- |
| cl.plant.antuco_thermal | gas | avg | 2026-01-02 00:00 | 2026-01-01 08:00 | 100.0 |
| cl.plant.antuco_thermal | gas | avg | 2026-01-02 00:00 | 2026-01-01 20:00 | 90.0 |
| cl.plant.antuco_thermal | gas | avg | 2026-01-02 01:00 | 2026-01-01 08:00 | 110.0 |
| cl.plant.antuco_thermal | gas | avg | 2026-01-02 01:00 | 2026-01-01 20:00 | 95.0 |

A single-axis ticker has one point per `ref_ts`, and a query of it that states an issue mode, known
at now included, is refused: "POWERGEN is a single-axis ticker, so a query of it takes no issue
mode". Each of the three methods replaces the issue mode the query had. {doc}`/howto/load-forecasts` and
{doc}`/howto/record-revisions` show the modes at work.

## Resampling

Resampling aggregates the points into buckets of `ref_ts`, each `every` long, with an aggregation,
as reduce does: daily totals of hourly points, say. In JSON, `{"every": "1 day", "agg": "sum"}`;
in Python, `.resample("1 day", "sum")`.

- `every` is a number and a unit, or several: minutes, hours, days, weeks, months or years, as
  `15 minutes`, `1 day` or `1 hour 30 minutes`. Refused: a text it can't read (`P1D`, ISO 8601's
  form, included), a length of 0, and months or years with a smaller unit, as `1 month 2 days`.
- Buckets are in the query's time zone, and labelled by their start. A day is a local day, 23 or 25
  hours long when the clocks change: in `America/Santiago`, 4 April 2026 has 25 hours, and the
  bucket of 6 September 2026 starts at 01:00, since its midnight doesn't exist. Weeks start on
  Monday, and months on the 1st.
- Hourly buckets keep a repeated hour, when the clocks go back, as a bucket of its own.
- Only a ticker of numbers is resampled, and the aggregation follows the rules of reduce, NULLs and
  types included.
- With `all`, each issue is resampled on its own.

Resampling comes after the operations, and before pivoting, so one query reduces, resamples and
pivots:

```python
daily = (
    query("GENFUEL_FC")
    .range("2026-01-02", "2026-01-03")
    .reduce("sum", "power_plant", "fuel")
    .pivot("scenario")
    .resample("1 day", "sum")
)
```

| ref_ts | avg | high |
| --- | --- | --- |
| 2026-01-02 | 382.0 | 461.0 |

```{note}
A local time in an hour that the clocks repeat, such as 23:00 on 4 April 2026 in Santiago, comes
twice in a result, once per offset. Python's `datetime` never finds such a time equal to a
`datetime` in another time zone, even the same instant (PEP 495). Compare those in UTC:
`ref_ts.astimezone(timezone.utc)`.
```

## The order of a query's parts

A query applies its parts in this order, whatever order the builder's methods were called in:

1. the range of `ref_ts`;
2. the issue mode;
3. the `under` selectors;
4. filter, keep and reduce: the reductions in one step when they share an aggregation, and
   otherwise one dimension at a time, in the ticker's dimension order;
5. resampling;
6. pivoting.

## The result

`read_points` returns a `QueryResult`:

- `ticker`: the ticker's definition;
- `time_zone`: the query's time zone, which every `ref_ts` and `issue_ts` of the result is in;
- `value_type`: the type of the values: the ticker's, or what the query's last aggregation gives,
  an int for `count`, and for `mean` a float, or a decimal on a `numeric` ticker;
- `names`: the columns. In the long format, a column per dimension left, in the ticker's order,
  then `ref_ts`, then `issue_ts` when the query reads every issue, then `value`. In the wide
  format, the columns that aren't pivoted in that order, then a column per combination of pivoted
  values;
- `records`: the rows' values, in the order of `names`, ordered by the dimensions' values, then
  `ref_ts` and `issue_ts`;
- `columns`: in the wide format, each pivoted column's values, by name, and empty otherwise.

`rows()` gives each row as a dict, by column name. `to_pandas()` and `to_polars()` give a
DataFrame, and need pandas or polars, which you install yourself: without it, they raise
`ModuleNotFoundError`, naming it. Each column's type follows its values:

| Values | pandas | polars |
| --- | --- | --- |
| float | `float64` | `Float64` |
| int | `Int64` | `Int64` |
| numeric | `object`, of `Decimal`s | `Decimal` |
| bool | `boolean` | `Boolean` |
| text, and dimensions | `str` | `String` |
| `ref_ts` and `issue_ts` | `datetime64[us, <time zone>]` | `Datetime("us", <time zone>)` |

Missing values are NaN, NA or NaT in pandas, and null in polars. A column with no values, none
read or only NULLs, is typed as `value_type`, or as text for a dimension: a count is an integer
column even when no point was counted.

### Reading in batches

`read_points` holds every row of its result in memory. `read_batches(query, size=10_000)` reads the
same rows, in the same order, a batch of at most `size` records at a time, so that a large result
never sits whole in memory, as the HTTP API streams points. It counts the rows first, in one
statement, so that its `ticker`, `time_zone`, `value_type`, `names`, `columns` and `rows`, their
number, are known before the first batch, and it raises the errors of `read_points` before it
returns. Its batches read the database as it was then, in one snapshot. It holds a connection
until it is closed, so read it in a `with` statement:

```python
from combupy.timeseries import read_batches

by_plant = query("POWERGEN").range("2026-01-01", "2027-01-01").keep("power_plant")
with read_batches(by_plant) as result:
    print(result.rows, "rows of", result.names)
    for batch in result:
        for record in batch:
            ...
```

`count_points(query)` gives only the count: the number of rows that `read_points` reads, and in
the wide format its pivoted `columns`, from a statement that reads no point.

## Errors

- `pydantic.ValidationError`: the query is malformed, whether read from JSON or built in Python,
  where the builder raises it at the method that made the mistake: an operation's object that names
  no operation or two, `include` with `exclude`, an empty list, an unknown time zone, a timestamp
  it can't read, an `every` it can't read, an issue mode other than the four.
- `QueryError`: the query doesn't fit its ticker. Its `problems` list every reason: dimensions
  missing or unknown, a number for a value dimension, `under` on a value dimension, a reduction or a
  resampling of a ticker that doesn't hold numbers, an issue mode on a single-axis ticker, an
  unknown entity or hierarchy in `under`, pivoted columns that clash.
- `LookupError`: there is no such ticker.
- `combupy.conf.SettingsError`: time series are off.
