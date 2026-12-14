---
description: The ticker files, tickers.tsv and ticker_dimensions.tsv - their columns and cells, the problems validate reports, the ticker plan that apply shows and carries out, in text and JSON, and the changes it refuses.
---

# Ticker files

The **ticker files** declare a project's tickers and their dimensions, beside its dataset folders:
`tickers.tsv` and `ticker_dimensions.tsv`, at the root of the data folder (`DATA_DIR`, `data/` by
default). `combupy apply` makes the project's tickers match them, as it makes the registry
match the dataset folders. {doc}`/topics/timeseries` describes tickers, and
{doc}`/topics/data-contract` the dataset folders.

The files follow the data contract's TSV format: UTF-8 text, a header line, then a row per line,
with cells separated by tabs. Their columns may come in any order, and an optional column may be
left out of the header. A file that isn't there declares nothing, and the files hold no instants.

## `tickers.tsv`

A row per ticker.

| Column | Required | Cell |
| --- | --- | --- |
| `code` | yes | the ticker's code: some text without spaces, such as `POWERGEN`, declared once |
| `name` | yes | the ticker's name, for people |
| `description` | no | what the ticker holds; empty by default |
| `unit` | no | the unit of its values, such as `MWh`; empty by default |
| `value_type` | yes | `float`, `int`, `numeric`, `bool` or `text` |
| `time_axis_mode` | yes | `single` or `double` |
| `data_table` | yes | the data table of its points: lower-case letters, digits and underscores, starting with a letter, in at most 63 characters; never `ticker`, `ticker_dimension`, `series`, `series_entity` or `alembic_version` |

## `ticker_dimensions.tsv`

A row per dimension of a ticker. Each ticker's rows give its dimensions in order: a ticker's first
row is its first dimension, wherever its rows are in the file. A ticker without rows has no
dimensions.

| Column | Required | Cell |
| --- | --- | --- |
| `ticker` | yes | the code of a ticker of `tickers.tsv` |
| `name` | yes | the dimension's name, as a data table is named, once per ticker; never `series_id`, `ref_ts`, `issue_ts` or `value` |
| `kind` | yes | `entity` or `value` |
| `entity_type` | no | an entity dimension's entity type, by its code; empty for a value dimension |
| `default` | no | the value that the ticker's existing series take when `apply` adds the dimension: a key, for an entity dimension, as references are in dataset files, or any text, for a value dimension |

A dimension added to a ticker that has series needs a default. A default sets no value for a
dimension that the ticker already has, or for a ticker that `apply` creates, but an entity default
is checked all the same, wherever it is given.

## An example

```{code-block} text
:caption: `data/tickers.tsv`

code	name	description	unit	value_type	time_axis_mode	data_table
POWERGEN	Power generation	Energy each power plant generates.	MWh	float	single	generation
POWERGEN_FC	Power generation forecast	Forecast of the energy each plant generates.	MWh	float	double	generation_forecast
```

```{code-block} text
:caption: `data/ticker_dimensions.tsv`

ticker	name	kind	entity_type	default
POWERGEN	power_plant	entity	power_plant	
POWERGEN	source	value		meter
POWERGEN_FC	power_plant	entity	power_plant	
POWERGEN_FC	scenario	value		
```

## Which commands read them

`combupy validate` and `combupy apply` read the ticker files when they are given no folder, and
the data folder holds either file. Given dataset folders, they leave the tickers alone.

Ticker files while time series are off are a usage error, exit code 2: "data holds ticker files,
but time series are off: turn TIMESERIES on (then run migrate), or remove them".

## Problems

Reading the files collects every problem, each with its file, line and column, as reading a dataset
folder does. A row with a problem is left out. `combupy validate` checks the files offline, without
the database, and prints a line for them after the dataset folders', with the number of tickers
read without a problem:

```text
data/tickers.tsv:4: code: the code must be some text without spaces, not 'POWER GEN'
data/tickers.tsv:4: value_type: the value type must be float, int, numeric, bool or text, not 'decimal'
data/tickers.tsv:4: data_table: the data table must be named in lower-case letters, digits and underscores, starting with a letter, in at most 63 characters, not 'Generation'
data/ticker_dimensions.tsv:6: name: the dimension value can't be named value: series_id, ref_ts, issue_ts and value are taken
data/ticker_dimensions.tsv:9: ticker: there is no ticker NOPE in tickers.tsv
data/ticker_dimensions.tsv:10: kind: the kind must be entity or value, not 'values'
data/ticker_dimensions.tsv:7: default: cl.commune.chillan is a commune, not a region
data/ticker_dimensions.tsv:8: default: warning: cl.plant.nope: no dataset folder claims it, so another dataset must claim it
data: 2 tickers, 7 errors, 1 warning
```

Offline, `validate` doesn't know which tickers have series, so it checks every default given. An
entity default that a dataset folder claims must be an entity of the dimension's entity type or a
subtype; one that no folder claims is a warning, as another dataset must claim it. `validate` exits
with 1 if the files have an error, as it does for a folder. It can't tell which changes `apply`
would refuse: those need the database, as the next sections describe.

`apply` refuses the files, and every folder with them, if they have a problem.

## The ticker plan

`combupy apply` compares the tickers the files declare with the database's, ticker by ticker, in
the order of their codes. The **ticker plan** is what makes the database's tickers match:

- a ticker only the files declare is created;
- a ticker both hold has the fields that differ updated, and each dimension the files append added,
  with its default;
- a ticker only the database holds is deleted, with its series and their points. With `--no-delete`,
  it stays.

A ticker whose code changes in the files is a delete of the old ticker, its points included, and a
create of the new one. Once
`tickers.tsv` exists, it lists every ticker of the project, so `apply` deletes a ticker created
from Python that it doesn't list.

`apply` shows the plan after the datasets' plans, and carries out both with `--execute`, in one
transaction, so that an entity dimension's default may name a key that a dataset claims in the
same run. The ticker plan's lines are a line of counts, then a line per entry:

```text
tickers: 1 create, 1 update, 1 dimension added, 1 delete
  - POWERCURT  Curtailed energy (MWh), with 1 series and 1 point
  ~ POWERGEN  description: "Energy each power plant generates." → "Energy each power plant generates, by the hour."
  + POWERGEN  dimension source, default meter
  + POWERGEN_FC  Power generation forecast (MWh): float points on a double axis in generation_forecast, by power_plant (power_plant) and scenario
```

- `+` a ticker created, with its definition, or a dimension added, with its default;
- `~` a ticker's fields updated, each as its old value, then its new one;
- `-` a ticker deleted, with the number of its series and points that go with it.

With nothing to change, the line of counts is `tickers: nothing to change`. With no ticker files,
or given folders, `apply` shows no line for the tickers.

### Changes `apply` refuses

The ticker plan changes a ticker as `update_ticker` and `add_dimension` would, and refuses what they
refuse:

- a change of a frozen field, the code, the value type, the time axis mode or the data table, of a
  ticker with series;
- a dimension removed, renamed, reordered, or of another kind or entity type;
- a dimension added to a ticker with series without a default;
- a data table that holds another kind of point than the ticker's.

It also refuses an entity default that isn't an entity of the dimension's type or a subtype, as
the registry holds it once the datasets are synced, wherever the files give one: a default that
`validate` reports as an error, or a key that no dataset claims, which `validate` can only warn
about.

A refusal is a violation, under the ticker's code, and every violation is listed. The plan breaks a
rule, so nothing changes, and `apply` exits with 1, the violations going to the standard error:

```text
combupy: error: the plan breaks a rule, so nothing has changed:
  POWERGEN: the ticker has series, so the new dimension source needs a default
```

The plan still shows a refused change that it can show, such as a dimension added without a
default (`+ POWERGEN  dimension source, no default`) or a frozen field's update. A dimension
removed, renamed or reordered has no line in the plan, only its violation.

### In JSON

`combupy apply --json` prints an object with `executed`, `plans`, `tickers` and `violations`.
`tickers` is null when the command doesn't read the ticker files, and otherwise holds the ticker
plan's entries, each list in the order of the codes:

```json
{
  "creates": [
    {
      "code": "POWERGEN_FC",
      "name": "Power generation forecast",
      "description": "Forecast of the energy each plant generates.",
      "unit": "MWh",
      "value_type": "float",
      "time_axis_mode": "double",
      "data_table": "generation_forecast",
      "dimensions": [
        {"name": "power_plant", "kind": "entity", "entity_type": "power_plant"},
        {"name": "scenario", "kind": "value", "entity_type": null}
      ]
    }
  ],
  "updates": [
    {
      "code": "POWERGEN",
      "changes": {
        "description": {
          "old": "Energy each power plant generates.",
          "new": "Energy each power plant generates, by the hour."
        }
      }
    }
  ],
  "added_dimensions": [
    {"ticker": "POWERGEN", "name": "source", "kind": "value", "entity_type": null, "default": "meter"}
  ],
  "deletes": [
    {
      "code": "POWERCURT",
      "name": "Curtailed energy",
      "description": "Energy each power plant could have generated, but was told not to.",
      "unit": "MWh",
      "value_type": "float",
      "time_axis_mode": "single",
      "data_table": "generation",
      "dimensions": [{"name": "power_plant", "kind": "entity", "entity_type": "power_plant"}],
      "series": 1,
      "points": 1
    }
  ]
}
```

- A create is the ticker's definition, as the files write it.
- An update gives each changed field's old and new values, by name.
- An added dimension's `default` is null when the files give none.
- A delete is the ticker's definition, with the numbers of its `series` and `points`.

A violation of the ticker plan is `{"ticker", "message"}`, in the same `violations` list as the
datasets' `{"dataset", "message"}`.

## From Python

`combupy.timeseries.ticker_files` reads the files with the project's catalog, never its
database: `read_ticker_files(folder)` returns what they declare and their problems, and
`validate_ticker_files` checks them as `validate` does. `combupy.timeseries.ticker_plan` plans the
changes (`plan_tickers`) and carries them out after a sync of datasets, in its transaction
(`sync_with_tickers`). The {doc}`API reference <api>` describes both modules.
