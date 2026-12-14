---
description: How to load forecasts with `issue_ts` - declare a double-axis ticker, write each forecast run with its issue time, and read the forecast as known at an instant, one run, or every run.
---

# How to load forecasts

A forecast is issued again and again for the same hours: every morning, a forecaster sends the
next day's generation of a solar plant, and the afternoon's numbers change from one run to the
next. A double-axis ticker keeps every run: each point carries the instant it is about, its
`ref_ts`, and the instant it was issued, its `issue_ts`. A query then reads the forecast as it was
known at any instant, a single run, or every run side by side.

This guide starts from the project that the {doc}`tutorial </tutorial/index>` builds, and loads
the forecaster's files with pandas, which you install yourself (`pip install pandas`).

## Declare a double-axis ticker

Add the forecast's ticker to the ticker files. Its `time_axis_mode` is `double`, and it has a
value dimension, `scenario`, for the forecaster's percentiles: a value dimension's values are
plain text, where an entity would be overkill.

```{code-block} text
:caption: `data/tickers.tsv`
:emphasize-lines: 3

code	name	description	unit	value_type	time_axis_mode	data_table
POWERGEN	Power generation	Energy each power plant generates.	MWh	float	single	generation
POWERGEN_FC	Power generation forecast	Forecast of the energy each plant generates.	MWh	float	double	generation_forecast
```

```{code-block} text
:caption: `data/ticker_dimensions.tsv`
:emphasize-lines: 3-4

ticker	name	kind	entity_type
POWERGEN	power_plant	entity	power_plant
POWERGEN_FC	power_plant	entity	power_plant
POWERGEN_FC	scenario	value	
```

A ticker's time axis mode can't change once it has series, so choose a double axis for any data
that is issued more than once for the same instant. Its points go in a data table of their own,
`generation_forecast`: a data table holds points of one time axis mode.

```console
$ combupy apply --execute
cl.curated: nothing to change
tickers: 1 create
  + POWERGEN_FC  Power generation forecast (MWh): float points on a double axis in generation_forecast, by power_plant (power_plant) and scenario

The plan is carried out.
```

## Write each run with its issue time

The forecaster sends a file per run, with the hours it forecasts and a column per percentile:

```{code-block} text
:caption: `forecasts/chillan_solar_2026-01-14.csv`

issued,hour,p50,p90
2026-01-14T08:00,2026-01-15T10:00,3.0,1.5
2026-01-14T08:00,2026-01-15T11:00,5.0,2.5
2026-01-14T08:00,2026-01-15T12:00,6.0,3.0
2026-01-14T08:00,2026-01-15T13:00,5.5,2.8
```

```{code-block} text
:caption: `forecasts/chillan_solar_2026-01-15.csv`

issued,hour,p50,p90
2026-01-15T08:00,2026-01-15T10:00,2.4,1.2
2026-01-15T08:00,2026-01-15T11:00,4.6,2.3
2026-01-15T08:00,2026-01-15T12:00,5.0,2.5
2026-01-15T08:00,2026-01-15T13:00,4.9,2.4
```

`write_points` takes a pandas or a polars DataFrame in long format, as it takes rows: a column for
each dimension, then `ref_ts`, `issue_ts` and `value`. So turn each file's percentile columns into
rows of the `scenario` dimension, name the columns after the ticker's, and write the run. Start
Python in the project's root:

```pycon
>>> import pandas as pd
>>> from combupy.timeseries import write_points
>>> for issued in ["2026-01-14", "2026-01-15"]:
...     run = pd.read_csv(f"forecasts/chillan_solar_{issued}.csv")
...     points = run.melt(id_vars=["issued", "hour"], var_name="scenario", value_name="value")
...     points = points.rename(columns={"issued": "issue_ts", "hour": "ref_ts"})
...     points["power_plant"] = "cl.plant.chillan_solar"
...     write_points("POWERGEN_FC", points)
```

The frame's column order and its index don't matter, and a missing value (NaN, NaT or NA) is
written as NULL, a point known to be missing. Timestamps without a time zone are local to
`TIME_ZONE`, `issue_ts` as well as `ref_ts`.

Each run is points of its own, since each point of a double-axis ticker is a series, a `ref_ts`
and an `issue_ts`. Writing a run again replaces its values, and leaves the other runs as they are.
A point without its `issue_ts` is refused:

```pycon
>>> write_points(
...     "POWERGEN_FC",
...     [
...         {
...             "power_plant": "cl.plant.chillan_solar",
...             "scenario": "p50",
...             "ref_ts": "2026-01-16T10:00",
...             "value": 3.1,
...         },
...     ],
... )
Traceback (most recent call last):
...
combupy.timeseries.points.PointError: the points of POWERGEN_FC are refused:
  row 1: the column issue_ts is missing
```

## Read the latest forecast

A query of a double-axis ticker reads, for each `ref_ts`, the point with the latest `issue_ts`
known at an instant: now, by the database's clock, unless the query says otherwise. Pivoting the
`scenario` dimension turns each percentile into a column:

```pycon
>>> from combupy.timeseries import query
>>> forecast = (
...     query("POWERGEN_FC")
...     .range("2026-01-15", "2026-01-16")
...     .filter(power_plant="cl.plant.chillan_solar")
...     .pivot("scenario")
... )
>>> for row in forecast.rows():
...     print(row["ref_ts"], row["p50"], row["p90"])
2026-01-15 10:00:00-03:00 2.4 1.2
2026-01-15 11:00:00-03:00 4.6 2.3
2026-01-15 12:00:00-03:00 5.0 2.5
2026-01-15 13:00:00-03:00 4.9 2.4
```

## Read the forecast as known at an instant

`known_at` reads the forecast as it stood at an instant: what a trader knew at noon the day before,
when the day-ahead market closed. Each hour then comes from the latest run issued at or before
noon on 14 January:

```pycon
>>> for row in forecast.known_at("2026-01-14T12:00").rows():
...     print(row["ref_ts"], row["p50"], row["p90"])
2026-01-15 10:00:00-03:00 3.0 1.5
2026-01-15 11:00:00-03:00 5.0 2.5
2026-01-15 12:00:00-03:00 6.0 3.0
2026-01-15 13:00:00-03:00 5.5 2.8
```

## Read one run, or every run

`issued_at` reads only the points of one run, issued at exactly that instant. An hour that the run
doesn't forecast is missing from the result, rather than taken from another run:

```pycon
>>> for row in forecast.issued_at("2026-01-15T08:00").rows():
...     print(row["ref_ts"], row["p50"], row["p90"])
2026-01-15 10:00:00-03:00 2.4 1.2
2026-01-15 11:00:00-03:00 4.6 2.3
2026-01-15 12:00:00-03:00 5.0 2.5
2026-01-15 13:00:00-03:00 4.9 2.4
```

`all_issues` reads every run, and keeps `issue_ts` as a column, between `ref_ts` and the values:

```pycon
>>> runs = (
...     query("POWERGEN_FC")
...     .range("2026-01-15", "2026-01-16")
...     .filter(power_plant="cl.plant.chillan_solar", scenario="p50")
...     .all_issues()
... )
>>> for row in runs.rows():
...     print(row["ref_ts"], row["issue_ts"], row["value"])
2026-01-15 10:00:00-03:00 2026-01-14 08:00:00-03:00 3.0
2026-01-15 10:00:00-03:00 2026-01-15 08:00:00-03:00 2.4
2026-01-15 11:00:00-03:00 2026-01-14 08:00:00-03:00 5.0
2026-01-15 11:00:00-03:00 2026-01-15 08:00:00-03:00 4.6
2026-01-15 12:00:00-03:00 2026-01-14 08:00:00-03:00 6.0
2026-01-15 12:00:00-03:00 2026-01-15 08:00:00-03:00 5.0
2026-01-15 13:00:00-03:00 2026-01-14 08:00:00-03:00 5.5
2026-01-15 13:00:00-03:00 2026-01-15 08:00:00-03:00 4.9
```

To compare the runs as a two-dimensional frame, a column per run, pivot the result in pandas:

```pycon
>>> frame = runs.read().to_pandas()
>>> by_run = frame.pivot(index="ref_ts", columns="issue_ts", values="value")
>>> print(by_run.to_csv(), end="")
ref_ts,2026-01-14 08:00:00-03:00,2026-01-15 08:00:00-03:00
2026-01-15 10:00:00-03:00,3.0,2.4
2026-01-15 11:00:00-03:00,5.0,4.6
2026-01-15 12:00:00-03:00,6.0,5.0
2026-01-15 13:00:00-03:00,5.5,4.9
```

`to_pandas` types `ref_ts` and `issue_ts` as timestamps in the query's time zone, and each other
column after its values; `to_polars` gives a polars DataFrame the same way.

The issue modes are for double-axis tickers only. A query of a single-axis ticker that names one
is refused, so that a forecast query of the wrong ticker fails loudly:

```pycon
>>> query("POWERGEN").filter(power_plant="cl.plant.chillan_solar").known_at("2026-01-14").rows()
Traceback (most recent call last):
...
combupy.timeseries.query_model.QueryError: the query of POWERGEN is refused:
  POWERGEN is a single-axis ticker, so a query of it takes no issue mode
```

The {doc}`query model topic guide </topics/queries>` describes the issue modes in full.
