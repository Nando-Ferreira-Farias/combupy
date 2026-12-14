# Writing points

`write_points(code, rows)` writes a ticker's points in bulk, in long format: one column per
dimension, then `ref_ts`, `issue_ts` on a double-axis ticker, and `value`. The examples write the
tickers of [tickers.md](tickers.md).

```python
from combupy.timeseries import write_points

write_points(
    "FPOWERGEN",
    [
        {
            "power_plant": "cl.plant.nuble_solar",
            "fuel": "solar",
            "scenario": "avg",
            "ref_ts": "2026-01-01T12:00",
            "value": 31.5,
        },
        {
            "power_plant": "cl.plant.nuble_solar",
            "fuel": "solar",
            "scenario": "avg",
            "ref_ts": "2026-01-01T13:00",
            "value": None,
        },
    ],
)
```

## Columns

- An entity dimension's value is an entity, its id or its **key**. It is checked once, when its
  **series** is first written: the entity exists, of the dimension's entity type or a subtype.
  Later writes to that series aren't checked again.
- A value dimension's value is text, never empty.
- `ref_ts` and `issue_ts` are datetimes, dates or ISO strings. A naive one, or a plain date, is
  local to TIME_ZONE; one with a UTC offset keeps it.
- `value` is of the ticker's value type. None is a **point** known to be missing (NULL), which
  reductions skip.
- A row gives every column of the ticker, and only those: a missing or unknown column refuses the
  write.

## What a write does

- The first write of a series registers it: there is no separate step.
- A point that exists (same series, `ref_ts`, and `issue_ts` on a double axis) takes the new value,
  so rerunning a loader is safe. When one call gives a point twice, its last row wins.
- Each call is one transaction. Anything wrong raises `PointError`, whose `problems` list every
  unknown entity and the first wrong row (`row N: <column>: ...`), and writes nothing.

## DataFrames

A pandas or a polars DataFrame in the same long format writes as rows do:
`write_points("FPOWERGEN", frame)`. Its index is ignored. A missing value (NaN, NaT, NA, null) is a
NULL point in `value`, and refuses the write in any other column. In pandas, an int column with
gaps becomes float64, which an `int` ticker refuses: give it the `Int64` dtype.

## Forecasts and revisions

On a double-axis ticker each `issue_ts` is a point of its own, so every forecast run and every
revision stays readable, and a query picks the issue it reads (the combupy-query skill).

- A forecast run: each of its points carries the run's issue time as `issue_ts`.
- A **revision**: write the corrected value with the same `ref_ts` and the revision's publication time
  as `issue_ts`. The first figure stays, under its own `issue_ts`.

```python
write_points(
    "FSOLARFC",
    [
        {
            "power_plant": "cl.plant.nuble_solar",
            "ref_ts": "2026-01-02T12:00",
            "issue_ts": "2026-01-01T06:00",
            "value": 30.0,
        },
        {
            "power_plant": "cl.plant.nuble_solar",
            "ref_ts": "2026-01-02T12:00",
            "issue_ts": "2026-01-02T06:00",
            "value": 28.5,
        },
    ],
)
```

A double-axis ticker refuses a point without an `issue_ts`, and a single-axis one refuses an
`issue_ts` column.

## Deleting

A series is named by its value of each of the ticker's dimensions, as a mapping:

| Call | Does |
| --- | --- |
| `delete_points("FPOWERGEN", series, "2026-01-01", "2026-01-02")` | deletes the series' points from `ref_ts` 2026-01-01 (included) until 2026-01-02 (excluded), every issue on a double axis; the series stays |
| `delete_series("FPOWERGEN", series)` | deletes the series and its points: an entity that no other series uses can then be removed |

where `series = {"power_plant": "cl.plant.nuble_solar", "fuel": "solar", "scenario": "avg"}`. A
range left open (None) reaches that end. A series named wrongly raises `SeriesError`. Deleting a
whole ticker is in [tickers.md](tickers.md).
