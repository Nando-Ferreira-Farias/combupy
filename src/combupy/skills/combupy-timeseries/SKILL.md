---
name: combupy-timeseries
description: Use when turning on combupy time series (TIMESERIES, combupy[timeseries]), creating or changing tickers and their dimensions (in Python, or in the ticker files tickers.tsv and ticker_dimensions.tsv), or writing or deleting a ticker's points, forecasts and revisions included.
---

# Loading combupy time series

A **ticker** is a kind of time series: its **dimensions**, unit, value type and
**time axis mode**. A **series** is the ticker with one value chosen for each dimension, and its
**points** are its values, each at a **ref_ts** (and an **issue_ts** on a double-axis ticker).
Tickers are data, not catalog: they are created at runtime with no migration, and the first ticker
that names a **data table** creates that table. Run commands from the project's folder as
`combupy <command>` (`uv run combupy <command>` in a uv project), and Python from there too, so
that combupy finds the project's settings.

## Steps

1. Turn time series on, once per project. Install `combupy[timeseries]`, set `TIMESERIES = True` in
   the settings module (TIMESERIES_SCHEMA and TIMESERIES_CHUNK_INTERVAL sit beside it), and run
   `combupy migrate` on a database with TimescaleDB. Done when TIMESERIES is on and
   `combupy migrate` prints `Applied timeseries_0001: the ticker and series tables`, or
   `No migrations to apply.` once it has.
2. Design each ticker (see Designing a ticker below). Done when each series the task loads is named
   by one value per dimension, and the code, value type, time axis mode and data table are ones to
   keep: they freeze with the ticker's first series.
3. Declare the tickers in the **ticker files**, as [tickers.md](tickers.md) lays them out, then run
   `combupy validate`. Done when it ends with `data: N tickers, 0 errors, W warnings`, where each
   warning names an entity default that another dataset claims. A project without `tickers.tsv`,
   whose loaders make their own tickers, calls `create_ticker` instead ([tickers.md](tickers.md)
   too), and goes on from step 6.
4. Read the plan: `combupy apply`. After the datasets' plans it prints `tickers: <counts>`, then a
   line per entry: `+` a ticker created or a dimension added, `~` a ticker's fields changed, `-` a
   ticker deleted, with the series and points that go with it. Add `--json` to read it as data.
   Done when every entry is one the task intended, each `-` above all.
5. Apply: `combupy apply --execute`. Done when it ends with `The plan is carried out.` To create and
   update tickers while keeping the ones the files no longer list, run
   `combupy apply --execute --no-delete` instead.
6. Write the points with `write_points`, as [points.md](points.md) shows. Done when it returns
   without `PointError`, and a query of the ticker (the combupy-query skill) reads back the points
   written.

`combupy validate` and `combupy apply` cover the ticker files only when given no folder. Once
`tickers.tsv` exists, it lists every ticker of the project: `combupy apply` deletes any other
ticker, such as one created from Python, with its series and points. Keep a project's tickers all
in the files, or all in Python.

## Designing a ticker

- Dimensions. An **entity dimension** names an entity type, and each of its values is an
  **entity** of that type or a subtype, given by its **key**: use one for real-world things the
  registry holds, such as a plant or a region, so that queries can select them **under** a
  hierarchy node. A **value dimension** holds plain text: a fuel, a scenario such as `avg` or
  `p90`, or the source of the data. Series have no dataset priority, so when two sources give the
  same figures, the source is a value dimension, and every query states which one it reads.
- Value type: `float`, `int`, `numeric` (exact decimals), `bool` or `text`. Only numbers can be
  reduced or resampled.
- Time axis mode: `single` keeps one value per `ref_ts`, and writing it again replaces it. `double`
  keeps each `issue_ts` as a point of its own: use it whenever one `ref_ts` gets several figures
  over time, such as forecast runs or **revisions**, so that each stays readable.
- Data table: the table in TIMESERIES_SCHEMA that holds the points. Tickers of one value type and
  time axis mode may share one, such as every hourly price.

## What a ticker holds you to

- Frozen fields. Once a ticker has series, its code, value type, time axis mode and data table are
  frozen. Its name, description and unit change at any time. A code changed in `tickers.tsv` is a
  delete of the old ticker, its points included, and a create of a new one.
- Dimensions. A ticker's dimensions are only ever appended: removing, renaming or reordering one is
  refused. A dimension appended to a ticker with series needs a default, the value every existing
  series takes. Every query of the ticker must then state the new dimension too.
- Deleting. A ticker with series is deleted only in a cascade, which deletes its series and points.
  Its data table stays.
- Entities. An **entity** that series use keeps its last **claim**: a sync that would remove it is
  refused with `<key>: it can't be removed while series of <tickers> use it`. Delete those series
  (`delete_series`) or their tickers first, then apply the dataset change: a ticker that the same
  `combupy apply` deletes doesn't free the entity.
- Lifetimes. Points are never compared with their entities' lifetimes: a point outside one is
  accepted, and keeping them consistent is the loader's job.

For the exact behaviour of each function, read the docstrings: `python -m pydoc combupy.timeseries`.
