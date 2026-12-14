---
description: How to record revisions - keep every published value of a series on a double-axis ticker, write a revision with its publication time, and read the values as published at any instant, or their whole history.
---

# How to record revisions

Measured data gets revised: the grid operator publishes each plant's generation the next morning,
then corrects some hours days later, once the meter readings are checked. Writing a correction
over a single-axis ticker's point replaces its value, so the value first published is lost, and
with it what every report built on it said. A double-axis ticker keeps both: each revision is a
point of its own, at the instant it was published, its `issue_ts`.

This guide starts from the project that the {doc}`tutorial </tutorial/index>` builds.

## Declare a double-axis ticker

A ticker's time axis mode is frozen once it has series, so data that gets revised needs a
double-axis ticker from its first load. Add one for the generation the grid operator publishes:

```{code-block} text
:caption: `data/tickers.tsv`
:emphasize-lines: 3

code	name	description	unit	value_type	time_axis_mode	data_table
POWERGEN	Power generation	Energy each power plant generates.	MWh	float	single	generation
POWERGEN_CEN	Published power generation	Energy each plant generates, as the grid operator publishes it.	MWh	float	double	generation_published
```

```{code-block} text
:caption: `data/ticker_dimensions.tsv`
:emphasize-lines: 3

ticker	name	kind	entity_type
POWERGEN	power_plant	entity	power_plant
POWERGEN_CEN	power_plant	entity	power_plant
```

```console
$ combupy apply --execute
cl.curated: nothing to change
tickers: 1 create
  + POWERGEN_CEN  Published power generation (MWh): float points on a double axis in generation_published, by power_plant (power_plant)

The plan is carried out.
```

## Write the first publication

Write the published values with their publication time as `issue_ts`. Start Python in the
project's root:

```pycon
>>> from combupy.timeseries import write_points
>>> hours = ["2026-01-15T10:00", "2026-01-15T11:00", "2026-01-15T12:00", "2026-01-15T13:00"]
>>> published = {
...     "cl.plant.antuco_hydro": [250.0, 250.0, 240.0, 240.0],
...     "cl.plant.chillan_solar": [2.0, 4.5, 5.25, 4.75],
... }
>>> write_points(
...     "POWERGEN_CEN",
...     [
...         {"power_plant": plant, "ref_ts": hour, "issue_ts": "2026-01-16T09:00", "value": value}
...         for plant, values in published.items()
...         for hour, value in zip(hours, values)
...     ],
... )
```

## Write a revision

Four days later, the operator corrects two hours of Chillán Solar. Write only the revised points,
at the revision's publication time. The other points keep their first publication, which stays as
it is:

```pycon
>>> write_points(
...     "POWERGEN_CEN",
...     [
...         {
...             "power_plant": "cl.plant.chillan_solar",
...             "ref_ts": hours[1],
...             "issue_ts": "2026-01-20T09:00",
...             "value": 4.75,
...         },
...         {
...             "power_plant": "cl.plant.chillan_solar",
...             "ref_ts": hours[2],
...             "issue_ts": "2026-01-20T09:00",
...             "value": 5.5,
...         },
...     ],
... )
```

## Read the latest values

A query reads, for each `ref_ts`, the point with the latest `issue_ts` known at an instant, now by
default. Each hour comes with its latest revision:

```pycon
>>> from combupy.timeseries import query
>>> solar = (
...     query("POWERGEN_CEN")
...     .range("2026-01-15", "2026-01-16")
...     .filter(power_plant="cl.plant.chillan_solar")
... )
>>> for row in solar.rows():
...     print(row["ref_ts"], row["value"])
2026-01-15 10:00:00-03:00 2.0
2026-01-15 11:00:00-03:00 4.75
2026-01-15 12:00:00-03:00 5.5
2026-01-15 13:00:00-03:00 4.75
```

## Read the values as published at an instant

To see what a report sent on 17 January saw, read the values as known then, before the revision:

```pycon
>>> for row in solar.known_at("2026-01-17").rows():
...     print(row["ref_ts"], row["value"])
2026-01-15 10:00:00-03:00 2.0
2026-01-15 11:00:00-03:00 4.5
2026-01-15 12:00:00-03:00 5.25
2026-01-15 13:00:00-03:00 4.75
```

Any query reads as known at an instant the same way, aggregations included. The day's total of
every plant, as first published and as revised:

```pycon
>>> total = (
...     query("POWERGEN_CEN")
...     .range("2026-01-15", "2026-01-16")
...     .reduce("sum", "power_plant")
...     .resample("1 day", "sum")
... )
>>> [row["value"] for row in total.known_at("2026-01-17").rows()]
[996.5]
>>> [row["value"] for row in total.rows()]
[997.0]
```

## Read the history of the values

`all_issues` reads every revision of every point, with its `issue_ts`. `issued_at` reads only the
points published at one instant: what a revision changed.

```pycon
>>> for row in solar.all_issues().rows():
...     print(row["ref_ts"], row["issue_ts"], row["value"])
2026-01-15 10:00:00-03:00 2026-01-16 09:00:00-03:00 2.0
2026-01-15 11:00:00-03:00 2026-01-16 09:00:00-03:00 4.5
2026-01-15 11:00:00-03:00 2026-01-20 09:00:00-03:00 4.75
2026-01-15 12:00:00-03:00 2026-01-16 09:00:00-03:00 5.25
2026-01-15 12:00:00-03:00 2026-01-20 09:00:00-03:00 5.5
2026-01-15 13:00:00-03:00 2026-01-16 09:00:00-03:00 4.75
>>> for row in solar.issued_at("2026-01-20T09:00").rows():
...     print(row["ref_ts"], row["value"])
2026-01-15 11:00:00-03:00 4.75
2026-01-15 12:00:00-03:00 5.5
```

## Fix a load, rather than revise

A revision is a new publication. A mistake in loading one is not: write the point again with the
same `issue_ts`, and its value is replaced. If the 20 January revision gave 5.4 for noon, not 5.5:

```pycon
>>> write_points(
...     "POWERGEN_CEN",
...     [
...         {
...             "power_plant": "cl.plant.chillan_solar",
...             "ref_ts": hours[2],
...             "issue_ts": "2026-01-20T09:00",
...             "value": 5.4,
...         }
...     ],
... )
>>> for row in solar.issued_at("2026-01-20T09:00").rows():
...     print(row["ref_ts"], row["value"])
2026-01-15 11:00:00-03:00 4.75
2026-01-15 12:00:00-03:00 5.4
```

`delete_points` deletes a series' points over a range of `ref_ts`, every revision included, to
remove a load made by mistake. The {doc}`time series topic guide </topics/timeseries>` describes
writing and deleting points in full.
