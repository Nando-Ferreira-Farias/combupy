---
description: How to add a dimension to a ticker that has series - append it in the ticker files with a default that every existing series takes, apply it, load the new series, and state the dimension in every query.
---

# How to add a dimension to a ticker

A ticker's dimensions often turn out too few: generation that came from the plants' own meters
now also comes from the grid operator, and the two sources must stay apart. Adding a dimension
refines a ticker without reloading its history. Every existing series takes a default value of
the new dimension, so its points stay where they are.

This guide adds a `source` dimension to the {doc}`tutorial </tutorial/index>`'s `POWERGEN`
ticker, whose points so far came from the plants' meters. The source of a series is a value
dimension, which every query states, rather than a priority between datasets: a point never hides
another.

## Append the dimension

Add the dimension's row at the end of the ticker's rows in `ticker_dimensions.tsv`:

```{code-block} text
:caption: `data/ticker_dimensions.tsv`
:emphasize-lines: 3

ticker	name	kind	entity_type
POWERGEN	power_plant	entity	power_plant
POWERGEN	source	value	
```

`POWERGEN` has series, so `apply` refuses to add a dimension without the value its series take:

```console
$ combupy apply
cl.curated: nothing to change
tickers: 1 dimension added
  + POWERGEN  dimension source, no default
combupy: error: the plan breaks a rule, so nothing has changed:
  POWERGEN: the ticker has series, so the new dimension source needs a default
```

Give it in the `default` column. The existing series take `meter`, the source of their points:

```{code-block} text
:caption: `data/ticker_dimensions.tsv`
:emphasize-lines: 1-3

ticker	name	kind	entity_type	default
POWERGEN	power_plant	entity	power_plant	
POWERGEN	source	value		meter
```

```console
$ combupy apply --execute
cl.curated: nothing to change
tickers: 1 dimension added
  + POWERGEN  dimension source, default meter

The plan is carried out.
```

A ticker's dimensions can only be appended: removing, renaming or reordering one, or changing its
kind or entity type, would change what its series are, and `apply` refuses it, listing every such
change. An entity dimension's default is a key, as references are in dataset files, and it must
name an entity of the dimension's entity type when `apply` runs, as a point's value must.

## State the dimension in every query

A query states an operation for every dimension of its ticker, so a query written before the
change is refused, rather than silently summing or splitting the sources:

```pycon
>>> from combupy.timeseries import query
>>> solar = (
...     query("POWERGEN")
...     .range("2026-01-15", "2026-01-16")
...     .filter(power_plant="cl.plant.chillan_solar")
... )
>>> solar.rows()
Traceback (most recent call last):
...
combupy.timeseries.query_model.QueryError: the query of POWERGEN is refused:
  every dimension needs an operation, and the dimension source has none
```

Filtering the new dimension by its default reads what the query read before:

```pycon
>>> for row in solar.filter(source="meter").rows():
...     print(row["source"], row["ref_ts"], row["value"])
meter 2026-01-15 10:00:00-03:00 2.1
meter 2026-01-15 11:00:00-03:00 4.5
meter 2026-01-15 12:00:00-03:00 5.2
meter 2026-01-15 13:00:00-03:00 4.8
```

## Load the new series

The grid operator's figures are series with another source. Points now give a value for every
dimension:

```pycon
>>> from combupy.timeseries import write_points
>>> hours = ["2026-01-15T10:00", "2026-01-15T11:00", "2026-01-15T12:00", "2026-01-15T13:00"]
>>> write_points(
...     "POWERGEN",
...     [
...         {"power_plant": "cl.plant.chillan_solar", "source": "cen", "ref_ts": hour, "value": value}
...         for hour, value in zip(hours, [2.0, 4.4, 5.3, 4.8])
...     ],
... )
```

Pivoting the source compares them side by side, with a column for each source, named after its
value:

```pycon
>>> compared = solar.pivot("source").read()
>>> compared.names
('power_plant', 'ref_ts', 'cen', 'meter')
>>> for row in compared.rows():
...     print(row["ref_ts"], row["cen"], row["meter"])
2026-01-15 10:00:00-03:00 2.0 2.1
2026-01-15 11:00:00-03:00 4.4 4.5
2026-01-15 12:00:00-03:00 5.3 5.2
2026-01-15 13:00:00-03:00 4.8 4.8
```

## From Python

A project that creates its tickers from Python, without ticker files, adds a dimension with
`add_dimension`, which takes the same default:
`add_dimension("POWERGEN", ValueDimension("source"), default="meter")`. In a project with ticker
files, change tickers in the files: `apply` brings the tickers in line with them, and refuses to
remove a dimension that a ticker has and the files lack. The
{doc}`time series topic guide </topics/timeseries>` describes every change a ticker accepts.
