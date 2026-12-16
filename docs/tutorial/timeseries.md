---
description: Part 5 of the tutorial - turn time series on, declare a ticker in the ticker files, load its points from Python, and query them through the registry's hierarchy.
---

# Part 5: Adding time series

The registry holds what the power plants are: their names, capacities and places in the
hierarchy, as they change. Time series hold what the plants do: how much energy each one generates,
hour by hour. In this part, you add hourly generation to the project, load a day of it, and query
it through the registry.

## Turning time series on

combupy stores time series in TimescaleDB, a PostgreSQL extension, and the time-series API comes
with the `timeseries` extra: install it with `pip install "combupy[timeseries]"`. The database
needs TimescaleDB available, as it is on Timescale's own service or in the
`timescale/timescaledb-ha` Docker image.

Then turn time series on in `grid/settings.py`:

```{code-block} python
:caption: `grid/settings.py`
:emphasize-lines: 32

"""Settings of the grid combupy project.

`COMBUPY_<NAME>` environment variables override the settings here. Keep secrets out of this
file: give the URL of the PostgreSQL database that holds the registry in COMBUPY_DATABASE_URL,
e.g. `postgresql://user:password@localhost/grid`.
"""

# The time zone in which plain dates in datasets mean local days.
TIME_ZONE = "America/Santiago"

# The modules that declare the catalog.
MODELS = ["grid.models"]

# The folder of the dataset folders, and the folder of the migrations, from the project's root.
DATA_DIR = "data"
MIGRATIONS_DIR = "migrations"

# The PostgreSQL schema that holds the registry.
REGISTRY_SCHEMA = "registry"

# The pool of connections to the database: how many stay open, how many more may open while they
# are all in use, and how many seconds a read waits for one when every connection is in use.
DATABASE_POOL_SIZE = 5
DATABASE_POOL_MAX_OVERFLOW = 10
DATABASE_POOL_TIMEOUT = 30

# The modules of the project's own combupy commands.
COMMANDS: list[str] = []

# Time series, on TimescaleDB: install combupy[timeseries] before you turn them on. Their schema,
# and the length of time each chunk of a data table covers, such as "7 days" or "12 hours".
TIMESERIES = True
TIMESERIES_SCHEMA = "timeseries"
TIMESERIES_CHUNK_INTERVAL = "7 days"

# The module of the project's routes, which its web application serves (combupy[api]).
ROOT_URLCONF = "grid.urls"

# Whether the web application's answer to an unexpected error shows the exception and its
# traceback. Turn it on only to develop.
DEBUG = False

# The origins whose web pages may call the web application from a browser, such as
# "https://dashboard.example.com".
CORS_ALLOWED_ORIGINS: list[str] = []

# The lists of the HTTP API come in pages: the number of results a page holds when a request
# gives no limit, and the most a request may ask for.
API_PAGE_LIMIT = 100
API_MAX_PAGE_LIMIT = 1000

# The most rows a response of points of the HTTP API holds: a query that reads more is refused.
API_MAX_POINTS = 1_000_000
```

`migrate` now creates the `timescaledb` extension when the database lacks it, then applies
combupy's time-series migration, which creates the tables that hold tickers and their series in
the `timeseries` schema:

```console
$ combupy migrate
Applied timeseries_0001: the ticker and series tables
```

When the database can't have TimescaleDB, `migrate` says why and changes nothing.

## Declaring a ticker

A **ticker** is a kind of time series: here `POWERGEN`, the energy each power plant generates, in
MWh. Its **dimensions** tell its series apart. `POWERGEN` has one, `power_plant`, an entity
dimension: its values are the registry's power plants.

Tickers are data, not code: adding one needs no migration. A project declares its tickers in two
files at the root of the data folder, the **ticker files**, which you review in version control
as you do the datasets:

```{code-block} text
:caption: `data/tickers.tsv`

code	name	description	unit	value_type	time_axis_mode	data_table
POWERGEN	Power generation	Energy each power plant generates.	MWh	float	single	generation
```

```{code-block} text
:caption: `data/ticker_dimensions.tsv`

ticker	name	kind	entity_type
POWERGEN	power_plant	entity	power_plant
```

- `value_type` is what the points hold: `float` numbers here.
- `time_axis_mode` is `single`: each point is about one instant, its `ref_ts`. A `double` axis
  also keeps the instant each point was issued, its `issue_ts`, for forecasts and revisions.
- `data_table` names the table the points are stored in, which combupy creates the first time a
  ticker names it.
- Each row of `ticker_dimensions.tsv` is a dimension of a ticker, in order: an `entity` dimension
  names its entity type.

With no folder, `validate` and `apply` cover the ticker files as well as the dataset folders.
`apply` shows the **ticker plan**, the tickers it creates, updates and deletes, after the
datasets' plans:

```console
$ combupy validate
data/cl.curated: 16 facts, 0 errors, 0 warnings
data: 1 ticker, 0 errors, 0 warnings
$ combupy apply --execute
cl.curated: nothing to change
tickers: 1 create
  + POWERGEN  Power generation (MWh): float points on a single axis in generation, by power_plant (power_plant)

The plan is carried out.
```

Once `tickers.tsv` exists, it lists every ticker of the project, as a dataset folder states every
fact of its dataset: `apply` deletes a ticker that the file no longer lists, with its series and
their points, unless you give it `--no-delete`.

## Loading points

A **series** is a ticker with one value for each of its dimensions: here, one series for each
power plant. Its **points** are its values, each at a `ref_ts`. Start Python in the project's root
with `python`, and write a few hours of generation with `write_points`, one row per point, in
long format: a column for each dimension, then `ref_ts` and `value`:

```pycon
>>> from combupy.timeseries import write_points
>>> hours = ["2026-01-15T10:00", "2026-01-15T11:00", "2026-01-15T12:00", "2026-01-15T13:00"]
>>> generation = {
...     "cl.plant.antuco_hydro": [250.0, 250.0, 240.0, 240.0],
...     "cl.plant.chillan_solar": [2.1, 4.5, 5.2, 4.8],
... }
>>> write_points(
...     "POWERGEN",
...     [
...         {"power_plant": plant, "ref_ts": hour, "value": value}
...         for plant, values in generation.items()
...         for hour, value in zip(hours, values)
...     ],
... )
```

A `ref_ts` without a time zone, as here, is local to `TIME_ZONE`. The first points of a series
register it, and its entity is checked then: an entity dimension's value must be an entity of the
dimension's type, given as the entity, its id or its key. A write is all or nothing, so this one
writes no point:

```pycon
>>> write_points("POWERGEN", [{"power_plant": "cl.region.nuble", "ref_ts": hours[0], "value": 1.0}])
Traceback (most recent call last):
...
combupy.timeseries.points.PointError: the points of POWERGEN are refused:
  power_plant: cl.region.nuble is a region, not a power_plant
```

Writing a point again replaces its value, so a loader can run again safely.

## Querying points

`query` builds a query of a ticker's points. It reads a range of `ref_ts`, from its start
(included) until its end (excluded), and it states one operation for each of the ticker's
dimensions, so that adding a dimension to the ticker later can't change what it means silently.
A filter keeps the series of the values it gives:

```pycon
>>> from combupy.timeseries import query
>>> solar = (
...     query("POWERGEN").range("2026-01-15", "2026-01-16").filter(power_plant="cl.plant.chillan_solar")
... )
>>> for row in solar.rows():
...     print(row["power_plant"], row["ref_ts"], row["value"])
cl.plant.chillan_solar 2026-01-15 10:00:00-03:00 2.1
cl.plant.chillan_solar 2026-01-15 11:00:00-03:00 4.5
cl.plant.chillan_solar 2026-01-15 12:00:00-03:00 5.2
cl.plant.chillan_solar 2026-01-15 13:00:00-03:00 4.8
```

The range's plain dates are local days, and the results' `ref_ts` are in `TIME_ZONE` too.

Here the registry and the time series work together. A reduce aggregates a dimension away, and
`under` applies it only to the entities below an entity in a hierarchy: the generation of the
plants in the Biobío region, summed hour by hour:

```pycon
>>> biobio = (
...     query("POWERGEN")
...     .range("2026-01-15", "2026-01-16")
...     .reduce("sum", "power_plant")
...     .under("power_plant", "cl.region.biobio", "geo_admin")
... )
>>> for row in biobio.rows():
...     print(row["ref_ts"], row["value"])
2026-01-15 10:00:00-03:00 250.0
2026-01-15 11:00:00-03:00 250.0
2026-01-15 12:00:00-03:00 240.0
2026-01-15 13:00:00-03:00 240.0
```

Only Antuco Hydro is in the Biobío region today: Chillán Solar's commune moved to the Ñuble region
in 2018. `under` reads the hierarchy as it stands now, unless `as_of` gives another instant. As
of 1 January 2018, both plants were in the Biobío region:

```pycon
>>> in_2018 = biobio.under("power_plant", "cl.region.biobio", "geo_admin", as_of="2018-01-01")
>>> for row in in_2018.rows():
...     print(row["ref_ts"], row["value"])
2026-01-15 10:00:00-03:00 252.1
2026-01-15 11:00:00-03:00 254.5
2026-01-15 12:00:00-03:00 245.2
2026-01-15 13:00:00-03:00 244.8
```

A keep leaves each of a dimension's values as its own rows, and resampling aggregates the points
into buckets of `ref_ts`, here local days: each plant's daily total.

```pycon
>>> daily = (
...     query("POWERGEN").range("2026-01-15", "2026-01-16").keep("power_plant").resample("1 day", "sum")
... )
>>> for row in daily.rows():
...     print(row["power_plant"], row["ref_ts"], row["value"])
cl.plant.antuco_hydro 2026-01-15 00:00:00-03:00 980.0
cl.plant.chillan_solar 2026-01-15 00:00:00-03:00 16.6
```

A query is a JSON document too, which `read_points` reads, so a query written in Python, in a
notebook or by another program means the same:

```pycon
>>> print(daily.model.model_dump_json(exclude_defaults=True))
{"ticker":"POWERGEN","from":"2026-01-15","until":"2026-01-16","dimensions":{"power_plant":{"keep":{}}},"resample":{"every":"1 day","agg":"sum"}}
>>> from combupy.timeseries import Query, read_points
>>> text = """
... {"ticker": "POWERGEN", "from": "2026-01-15", "until": "2026-01-16",
...  "dimensions": {"power_plant": "keep"}, "resample": {"every": "1 day", "agg": "sum"}}
... """
>>> read_points(Query.model_validate_json(text)).rows() == daily.rows()
True
```

## What's next

You have been through the whole loop: a catalog, its migrations, a dataset, its plan, reads as of
an instant, and time series on the registry's entities. From here:

- the {doc}`topic guides </topics/index>` explain each part in depth: how several datasets share
  an entity and which one readers see, how a sync plans its changes, every file of the data
  contract, tickers and their points, and every part of a query;
- the {doc}`how-to guides </howto/index>` change this project: correcting a source with a
  curated dataset, splitting an entity type into subtypes, inserting a level in a hierarchy,
  loading forecasts, recording revisions, adding a dimension to a ticker, and sharing a data table
  between tickers;
- the {doc}`reference </reference/index>` describes every command, setting, file and class, and
  the query model's JSON shape.
