---
description: How to share a data table between tickers - name the same data table for related tickers whose points are of one kind, see a ticker of another kind refused, and read each ticker on its own.
---

# How to share a data table between tickers

Each ticker names the data table its points are stored in, and the first ticker that names a data
table creates it, as a TimescaleDB hypertable. Related tickers whose points are of the same kind,
such as every hourly energy figure of the power plants, or every hourly market price, can share
one: a project then keeps a few large data tables rather than one per ticker. Their points never
mix, since each series belongs to one ticker.

This guide adds a curtailment ticker to the {doc}`tutorial </tutorial/index>`'s project, beside
`POWERGEN`, in its data table `generation`.

## Name the same data table

Curtailment is the energy a plant could have generated, but was told not to: hourly MWh per
plant, as generation is. Declare its ticker with the data table `generation`:

```{code-block} text
:caption: `data/tickers.tsv`
:emphasize-lines: 3

code	name	description	unit	value_type	time_axis_mode	data_table
POWERGEN	Power generation	Energy each power plant generates.	MWh	float	single	generation
POWERCURT	Curtailed energy	Energy each power plant could have generated, but was told not to.	MWh	float	single	generation
```

```{code-block} text
:caption: `data/ticker_dimensions.tsv`
:emphasize-lines: 3

ticker	name	kind	entity_type
POWERGEN	power_plant	entity	power_plant
POWERCURT	power_plant	entity	power_plant
```

```console
$ combupy apply --execute
cl.curated: nothing to change
tickers: 1 create
  + POWERCURT  Curtailed energy (MWh): float points on a single axis in generation, by power_plant (power_plant)

The plan is carried out.
```

Tickers that share a data table need not share their dimensions: a ticker of the plants'
generation by fuel could name `generation` too.

## Keep one kind of point in each data table

A data table holds the points of one value type and one time axis mode, those of the first ticker
that names it. A ticker whose points are of another kind is refused, such as a double-axis
forecast:

```{code-block} text
:caption: `data/tickers.tsv`
:emphasize-lines: 4

code	name	description	unit	value_type	time_axis_mode	data_table
POWERGEN	Power generation	Energy each power plant generates.	MWh	float	single	generation
POWERCURT	Curtailed energy	Energy each power plant could have generated, but was told not to.	MWh	float	single	generation
POWERGEN_FC	Power generation forecast	Forecast of the energy each plant generates.	MWh	float	double	generation
```

```{code-block} text
:caption: `data/ticker_dimensions.tsv`
:emphasize-lines: 4

ticker	name	kind	entity_type
POWERGEN	power_plant	entity	power_plant
POWERCURT	power_plant	entity	power_plant
POWERGEN_FC	power_plant	entity	power_plant
```

```console
$ combupy apply
cl.curated: nothing to change
tickers: 1 create
  + POWERGEN_FC  Power generation forecast (MWh): float points on a double axis in generation, by power_plant (power_plant)
combupy: error: the plan breaks a rule, so nothing has changed:
  POWERGEN_FC: the data table generation holds single-axis points, not double-axis points
```

Give the forecast a data table of its own, which the first double-axis ticker naming it creates:

```{code-block} text
:caption: `data/tickers.tsv`
:emphasize-lines: 4

code	name	description	unit	value_type	time_axis_mode	data_table
POWERGEN	Power generation	Energy each power plant generates.	MWh	float	single	generation
POWERCURT	Curtailed energy	Energy each power plant could have generated, but was told not to.	MWh	float	single	generation
POWERGEN_FC	Power generation forecast	Forecast of the energy each plant generates.	MWh	float	double	generation_forecast
```

```console
$ combupy apply --execute
cl.curated: nothing to change
tickers: 1 create
  + POWERGEN_FC  Power generation forecast (MWh): float points on a double axis in generation_forecast, by power_plant (power_plant)

The plan is carried out.
```

## Read each ticker on its own

Write curtailment as any ticker's points. A query reads one ticker, whichever data table it
shares:

```pycon
>>> from combupy.timeseries import query, tickers, write_points
>>> [(ticker.code, ticker.data_table) for ticker in tickers()]
[('POWERCURT', 'generation'), ('POWERGEN', 'generation'), ('POWERGEN_FC', 'generation_forecast')]
>>> write_points(
...     "POWERCURT",
...     [
...         {"power_plant": "cl.plant.chillan_solar", "ref_ts": "2026-01-15T12:00", "value": 1.3},
...         {"power_plant": "cl.plant.chillan_solar", "ref_ts": "2026-01-15T13:00", "value": 0.9},
...     ],
... )
>>> for code in ["POWERGEN", "POWERCURT"]:
...     solar = (
...         query(code)
...         .range("2026-01-15T12:00", "2026-01-15T14:00")
...         .filter(power_plant="cl.plant.chillan_solar")
...     )
...     print(code, [row["value"] for row in solar.rows()])
POWERGEN [5.2, 4.8]
POWERCURT [1.3, 0.9]
```

## Before you choose

- A ticker's data table is frozen once it has series, as its value type and time axis mode are:
  points never move between data tables. Until then, `apply` may change it.
- A data table stays when its last ticker is deleted, empty, since deleting a ticker deletes its
  series and their points. It keeps its kind of point: a later ticker may name it again, if its
  points are of that kind.
- Name a data table after what its tickers' points are, such as `generation` or `prices_hourly`,
  rather than after one ticker.
