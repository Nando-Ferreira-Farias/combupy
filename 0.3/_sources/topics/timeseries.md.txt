---
description: Time series in combupy - turning them on, tickers and their dimensions, series and points, single and double time axes, data tables, changing and deleting tickers, writing and deleting points, the entities series use, and what the database holds.
---

# Time series

combupy keeps time series beside the registry, in the same PostgreSQL database, on TimescaleDB:
the hourly generation of each power plant, the forecasts of each day's prices, a region's monthly
demand. Their dimensions can be the registry's entities, so that a query sums the plants under a
region as its hierarchy stood at any instant. This guide describes tickers, their series and
points, and how they are written. {doc}`queries` describes how they are read.

## Turning time series on

Time series are off until a project turns them on:

1. Install `combupy[timeseries]`, which brings Pydantic, for the query model.
2. Set `TIMESERIES = True` in the settings module. `TIMESERIES_SCHEMA` names the schema that holds
   them, `timeseries` by default, and `TIMESERIES_CHUNK_INTERVAL` the length of each chunk of a
   data table, 7 days by default (see {doc}`settings`).
3. Run `combupy migrate` on a database whose server has TimescaleDB. It creates the `timescaledb`
   extension, then applies combupy's time-series migration, which makes the ticker and series tables:

   ```console
   $ combupy migrate
   Applied timeseries_0001: the ticker and series tables
   ```

With time series on, combupy stops if Pydantic is missing, naming `combupy[timeseries]`, and
`migrate` stops with exit code 1, having changed nothing, if the database can't have TimescaleDB.
The time-series functions raise `combupy.conf.SettingsError` while time series are off.

## Tickers

A **ticker** is a kind of time series, such as the energy each power plant generates. Its
definition is a `combupy.timeseries.Ticker`:

```python
from combupy.timeseries import EntityDimension, Ticker, create_ticker

create_ticker(
    Ticker(
        "POWERGEN",
        "Power generation",
        value_type="float",
        time_axis_mode="single",
        data_table="generation",
        dimensions=[EntityDimension("power_plant", "power_plant")],
        description="Energy each power plant generates.",
        unit="MWh",
    )
)
```

- `code` names the ticker: some text without spaces. Points and queries name the ticker by it.
- `name`, `description` and `unit` are labels, for people.
- `value_type` is the type of its values: `float`, `int`, `numeric` (exact decimals), `bool` or
  `text`. Only numbers can be reduced or resampled.
- `time_axis_mode` is `single` or `double` (see [Time axes](#time-axes)).
- `data_table` names the table that holds its points (see [Data tables](#data-tables)).
- `dimensions` are what tells its series apart, in order. An `EntityDimension` holds the
  registry's entities of one entity type, or of its subtypes, given by the entity type's class or
  code. A `ValueDimension` holds plain text, such as a fuel, a scenario, or the source of the
  figures. A ticker may have no dimensions, and then has one series.

Dimensions and data tables are named in lower-case letters, digits and underscores, starting with a
letter, in at most 63 characters. A dimension can't be named `series_id`, `ref_ts`, `issue_ts` or
`value`, the columns of a ticker's points, and a data table can't take the name of a ticker or series
table: `ticker`, `ticker_dimension`, `series`, `series_entity` or
`alembic_version`.

Tickers are data, not catalog: they are created at runtime, and need no migration. A project
declares them in its {doc}`ticker files </reference/ticker-files>`, which `combupy apply` creates,
changes and deletes them to match, or makes them from Python, as a loader that makes its own
tickers does. Keep a project's tickers all in the files, or all in Python: once `data/tickers.tsv`
exists, `combupy apply` deletes the tickers it doesn't list.

`get_ticker(code)` reads a ticker's definition, and `tickers()` every ticker's, by code, or a page
of them: `tickers(after="FPOWERGEN", limit=100)` reads at most 100, whose codes come after
`FPOWERGEN`. An unknown ticker raises `LookupError`. A refused definition raises `TickerError`, whose `problems` list every
reason, having changed nothing:

```text
combupy.timeseries.definitions.TickerError: the ticker POWERINT is refused:
  the data table generation holds float points, not int points
```

## Series and points

A **series** is a ticker with one value chosen for each of its dimensions, such as the
`POWERGEN` of `cl.plant.antuco_hydro`. A series is registered the first
time points are written to it, and has no other definition.

`series_of(code, values)` lists a ticker's series, each a `Series` with its numeric `id` and its
value of each dimension, an entity dimension's as the entity's id. `values` keeps the series with
the values it gives, by dimension, an entity given as the entity, its id or its key:
`series_of("POWERGEN", {"power_plant": "cl.plant.antuco_hydro"})`. `query_series(id)` starts a
query of one series, by its id, which reads its points once it is given a range (see
{doc}`queries`).

A **point** is a series' value at an instant, its `ref_ts`: the energy generated in the hour from
`ref_ts`, say. A value may be NULL, a point known to be missing, which is not the same as no point.

### Time axes

A ticker's **time axis mode** says what its points are indexed by:

- `single`: by `ref_ts` alone. A series has one value per `ref_ts`, and writing it again replaces
  it. It suits measurements, which are what they are.
- `double`: by `ref_ts` and `issue_ts`, the instant the value was issued. A series keeps a value per
  `issue_ts` of each `ref_ts`, so every forecast run, and every **revision** of a published
  figure, stays beside the earlier ones, and a query reads the issue it means: the figures as known
  at an instant, one run, or every issue (see {doc}`queries`). It suits forecasts, and figures
  that are corrected after they are published.

{doc}`/howto/load-forecasts` and {doc}`/howto/record-revisions` show both uses of a double axis.

### Data tables

A **data table** is where a ticker's points are stored: a table in `TIMESERIES_SCHEMA`, which the
first ticker that names it creates, as a TimescaleDB hypertable on `ref_ts`. A data table holds the
points of one value type and one time axis mode, those of that first ticker, and a ticker whose
points are of another kind is refused. Tickers whose points are of the same kind may share a data
table, such as every hourly energy figure, so that a project keeps a few large tables rather than
one per ticker. Their points never mix, since each series belongs to one ticker.

A data table stays when its last ticker is deleted, empty, and a later ticker may name it again.
{doc}`/howto/share-a-data-table` shows a data table shared, and a ticker of another kind refused.

## Changing a ticker

`update_ticker(code, ...)` changes the fields of the ticker `code` that it is given.
`new_code=` gives a new code:

```python
from combupy.timeseries import update_ticker

update_ticker("POWERGEN", description="Energy each power plant generates, by the hour.")
```

- The labels, `name`, `description` and `unit`, change at any time.
- The **frozen fields**, `code`, `value_type`, `time_axis_mode` and `data_table`, change only while
  the ticker has no series. After that, they are refused: points never change type, never lose or
  gain an axis, and never move between data tables.

```text
combupy.timeseries.definitions.TickerError: the ticker POWERGEN is refused:
  the ticker has series, so its value type can't change from float to int
```

A ticker's dimensions are only ever appended. Removing, renaming or reordering one is refused, even
before the first series, as is changing a dimension's kind or entity type: a query names every
dimension, so a dimension that changed would change what the queries already written mean.
`add_dimension(code, dimension, *, default=None)` appends one, as `update_ticker`'s
`dimensions` and `defaults` do:

```python
from combupy.timeseries import ValueDimension, add_dimension

add_dimension("POWERGEN", ValueDimension("source"), default="meter")
```

Every existing series takes the default as its value of the new dimension, so a ticker with series
needs one, refused otherwise: "the ticker has series, so the new dimension source needs a
default". An entity dimension's default is an entity, an id or a key, of the dimension's entity
type or a subtype. Queries of the ticker then state an operation for the new dimension too, and a
query written before it is refused until it does. {doc}`/howto/add-a-dimension` shows it from the
ticker files.

`delete_ticker(code, *, cascade=False)` deletes a ticker. One that has series is deleted only
with `cascade=True`, which deletes its series and their points too, and refused otherwise:

```text
combupy.timeseries.definitions.TickerError: the ticker POWERGEN is refused:
  the ticker has series: delete it with cascade=True to delete them and their points too
```

## Writing points

`write_points(code, rows)` writes a ticker's points, given in long format: a row per point, with
a column per dimension, then `ref_ts`, `issue_ts` on a double-axis ticker, and `value`.

```python
from combupy.timeseries import write_points

write_points(
    "POWERGEN",
    [
        {"power_plant": "cl.plant.antuco_hydro", "ref_ts": "2026-01-15T10:00", "value": 250.0},
        {"power_plant": "cl.plant.chillan_solar", "ref_ts": "2026-01-15T10:00", "value": 2.1},
    ],
)
```

- An entity dimension's value is an entity, its id or its key. It is checked when its series is
  first written: the entity exists, of the dimension's entity type or a subtype. A series whose
  entity later changes type stays writable.
- A value dimension's value is text, and can't be empty.
- `ref_ts` and `issue_ts` are datetimes, or text in ISO 8601, such as `2026-01-15T10:00`; a plain
  date is midnight. One without a time zone is local to `TIME_ZONE`.
- `value` is a Python value of the ticker's value type, such as a `Decimal` for `numeric`, or None,
  stored as NULL. Text is never parsed: a float ticker refuses `"2.5"`. A float ticker takes
  integers, but an int ticker refuses a float, even a whole one.

A point that exists takes the new value: writing a load again corrects it, and writes no
duplicates. When one call writes a point more than once, the last row wins. Points are written in
bulk, through PostgreSQL's COPY, and each call is one transaction: anything wrong refuses the whole
call with `PointError`, whose `problems` list every reason, and writes nothing:

```text
combupy.timeseries.points.PointError: the points of POWERGEN are refused:
  row 1: the column power_plant is missing
  row 1: the column colour is unknown: POWERGEN's columns are power_plant, ref_ts and value
  row 1: the column issue_ts is unknown: POWERGEN is a single-axis ticker, so its points have no issue_ts
```

Points are never compared with the lifetimes of their entities: a point outside its plant's
lifetime is accepted, and keeping them consistent is the loader's job.

### From DataFrames

`rows` may also be a pandas or a polars DataFrame, with a column per column of the ticker. Its
index is ignored, so a column that pandas keeps in the index, after a `set_index`, is missing until
`reset_index` puts it back. Missing values, NaN, NaT, NA or null, are written as NULL. combupy
imports neither library until a call needs it.

pandas stores an integer column that has gaps as float64, whose values an int ticker refuses
("row 1: value: UNITS holds int values, and 3.0 is a float, not an int", for a ticker `UNITS`).
Give such a column the nullable `Int64` dtype:

```python
frame["value"] = frame["value"].astype("Int64")
```

## Deleting series and points

`delete_series(code, series)` deletes a series, with its points. `series` gives its value of each
of the ticker's dimensions, by name:

```python
from combupy.timeseries import delete_points, delete_series

delete_series("POWERGEN", {"power_plant": "cl.plant.chillan_solar"})
delete_points("POWERGEN", {"power_plant": "cl.plant.antuco_hydro"}, "2026-01-15", "2026-01-16")
```

`delete_points(code, series, from_=None, until=None)` deletes a series' points whose `ref_ts` is
from `from_`, included, until `until`, excluded; None leaves that side open. On a double-axis
ticker, it deletes every issue of those `ref_ts`. The series stays, even with no points left.

A series named wrongly, by a dimension missing or unknown, or a value its dimension can't hold,
raises `SeriesError`, and one that doesn't exist `LookupError`. Its `dimensions` gives each named
dimension's problem, by the name given, as the HTTP API's series filters name them:

```text
combupy.timeseries.store.SeriesError: the series of POWERGEN is refused:
  the dimension power_plant is missing
  POWERGEN has no dimension plant
```

## The entities that series use

An entity that a series uses, as its value of an entity dimension or as a dimension's default,
stays in the registry: a sync that would remove it, by dropping its last claim, is refused by the
rule `entities_that_series_use_stay`, and changes nothing:

```text
combupy: error: the plan breaks a rule, so nothing has changed:
  cl.curated: cl.plant.chillan_solar: it can't be removed while series of POWERGEN use it
```

Delete those series, or their tickers, then apply the dataset again. A ticker that the same
`combupy apply` deletes doesn't free the entity, since the datasets are synced before the ticker
files. With time series on, a sync that removes entities reads the series tables to find the
series that use them, so `combupy migrate` must have made them first. A point outside an entity's
lifetime is not refused: only the entity's removal is.

## Locks and transactions

Each function of `combupy.timeseries` runs in a transaction of its own. `TickerStore` does the
same on a connection that the caller's transaction owns, so that one transaction changes several
tickers, or changes tickers and writes points.

Changes to a ticker serialize on a lock of its own. Writers of points take it shared, so they
write alongside each other, while a change to the ticker, or its deletion, waits for the writes in
progress, and they for it. `combupy apply --execute` takes the lock of every ticker, in the order of
their codes, before it changes any. Queries take no lock.

## In the database

Time series live in one PostgreSQL schema, `TIMESERIES_SCHEMA`:

- the ticker and series tables, which combupy's time-series migration creates: `ticker`,
  `ticker_dimension`, `series` and `series_entity`, which links each series to the entities it
  uses, with foreign keys to the registry's `entity`, and the migration chain's own
  `alembic_version`;
- the data tables, created at runtime. Each has the columns `series_id`, `ref_ts`, `issue_ts` on a
  double axis, and `value`, with the primary key `(series_id, ref_ts[, issue_ts])`, and is a
  hypertable on `ref_ts` in chunks of `TIMESERIES_CHUNK_INTERVAL`, with no compression or
  retention policy.

Data tables have no foreign key to `series`, since checking one for every point made loading
points much slower: whatever deletes a series deletes its points in the same transaction. `combupy makemigrations` compares the
registry's schema only, so it never sees the time-series schema, and turning time series off
leaves the registry's migrations as they were.
