---
name: combupy-query
description: Use when reading a combupy ticker's points, in Python with query(), as a JSON query (the query model), or over HTTP from a combupy server: choosing filter, keep, reduce or pivot for each dimension, selecting entities under a hierarchy node, resampling into time buckets, or reading a double-axis ticker's forecasts and revisions with known_at, at or all.
---

# Querying combupy time series

A **query** reads one **ticker**'s **points** over a half-open `ref_ts` range, and states exactly
one operation for every **dimension** of the ticker. A query that leaves a dimension out, or names
one the ticker lacks, is refused: so a dimension added to the ticker later never changes what a
query means. There is one query model, built in Python or written as JSON: both give the same model
and the same result, and the JSON form is the contract. Each query runs as one SQL statement, so
aggregate and pivot in the query rather than in Python afterwards. Run Python from the project's
folder, so that combupy finds the project's settings. To query a combupy server over HTTP instead,
from any language or another machine, follow [http.md](http.md), whose steps send the same query.

## Steps

1. Read the ticker's definition: `get_ticker("FPOWERGEN")`, from `combupy.timeseries`. Done when
   you know each dimension's name and kind (entity or value), the value type, and the time axis
   mode.
2. State one operation per dimension, from the table below. Done when every dimension has exactly
   one, and the dimensions left as columns are those the task tells apart.
3. Narrow an entity dimension with **under** when the task names a group in a hierarchy, such as
   every plant of a region. Done when each selector names its entity, its hierarchy, and an
   `as_of` if the tree of another instant than now is the one meant.
4. Set the range: `from` (included) and `until` (excluded), either left open, in the query's
   `time_zone` (default: TIME_ZONE), where a plain date is local midnight. `until_inclusive` reads
   `until` too. Done when the range holds exactly the `ref_ts` the task asks about, and ranges
   meant to sit side by side share their boundary.
5. On a double-axis ticker, pick the **issue mode**: left out, the query reads **known at** now; see
   [query-model.md](query-model.md) for `known_at`, `at` and `all`. A single-axis ticker takes
   none, not even `"known_at"`. Done when the mode reads the issue the task means: the forecast current at an instant, one
   run, or every run side by side.
6. **Resample** when the task asks for coarser time than the points, such as daily totals:
   `{"every": "1 day", "agg": "sum"}`. Done when the bucket length and aggregation are the task's,
   and only a ticker of numbers is resampled.
7. Read it, and check the result's columns, `names`. Done when they are the columns the task needs,
   in the long or the wide format, and the result holds rows. A query that reads no rows matched
   nothing: check its range, filter values and selectors, as an unknown entity in `under` is
   reported only then.

## The operations

| Operation | JSON (the dimension's entry) | Python | The dimension in the result |
| --- | --- | --- | --- |
| **filter** | `"cl.plant.nuble_solar"`, `["diesel", "fuel_oil"]` | `.filter(fuel=["diesel", "fuel_oil"])` | only the values given, as a column |
| **keep** | `"keep"`, `{"keep": {"exclude": "coal"}}` | `.keep("fuel", exclude="coal")` | every value, each as its own rows |
| **reduce** | `{"reduce": "sum", "include": ["diesel", "fuel_oil"]}` | `.reduce("sum", "fuel", include=["diesel", "fuel_oil"])` | gone: points that differ only by it are aggregated into one |
| **pivot** | `"pivot"`, `{"pivot": {"include": ["avg", "p90"]}}` | `.pivot("scenario")` | each value a column of the wide format |

- An entity dimension's values are keys (or ids, as integers), and results show keys. A value
  dimension's values are text.
- keep, reduce and pivot apply to every value, or only the ones `include` gives, or all but the
  ones `exclude` gives: one value or a list, never both.
- reduce aggregates with `sum`, `mean`, `min`, `max` or `count`, and needs a value type of numbers
  (`float`, `int`, `numeric`). NULL points are skipped, and a group of only NULL points gives NULL,
  `count` too. Reduced dimensions that share an aggregation reduce in one step over all their
  points (a mean of the points, not of means); with different aggregations, one at a time, in the
  ticker's dimension order.
- The words `keep` and `pivot` name operations, so a filter by the value `keep` is `["keep"]`.

A query applies its parts in this order: range, issue mode, under, filter, keep and reduce,
resample, pivot. So "sum the fuels, then daily totals, a column per scenario" is one query:

```json
{
  "ticker": "FPOWERGEN",
  "from": "2026-01-01",
  "until": "2026-02-01",
  "time_zone": "America/Santiago",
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

It reads the January liquid-fuel generation of every plant under Ñuble, in daily totals of local
days: its `names` are `ref_ts`, then a column per scenario, such as `avg` and `p90`. In Python, the
builder makes the same query, and either form reads the same result:

```python
from combupy.timeseries import Query, query, read_points

built = (
    query("FPOWERGEN", time_zone="America/Santiago")
    .range("2026-01-01", "2026-02-01")
    .reduce("sum", "power_plant")
    .under("power_plant", "cl.region.nuble", "geo_admin")
    .reduce("sum", "fuel", include=["diesel", "fuel_oil"])
    .pivot("scenario")
    .resample("1 day", "sum")
)
text = built.model.model_dump_json(exclude_none=True)  # the query as JSON
result = read_points(Query.model_validate_json(text))  # or built.read()
rows = result.rows()  # or result.to_pandas(), or result.to_polars()
```

[query-model.md](query-model.md) holds every field of the JSON form, the issue modes, resampling,
the result's formats and the refusals.
