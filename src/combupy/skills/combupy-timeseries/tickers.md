# Declaring tickers

A project declares its tickers in two **ticker files** at the root of DATA_DIR, beside the dataset
folders, or creates them from Python. The files follow the data contract's TSV format: UTF-8 text,
a header line then one row per line, cells separated by TABs, columns in any order.

| File | Columns | Rows are |
| --- | --- | --- |
| `tickers.tsv` | `code`, `name`, `description`, `unit`, `value_type`, `time_axis_mode`, `data_table` | one ticker each; `description` and `unit` may be left out |
| `ticker_dimensions.tsv` | `ticker`, `name`, `kind`, `entity_type`, `default` | one dimension each, in the ticker's order; `entity_type` and `default` may be left out |

## Cells

- `code`: some text without spaces, such as `FPOWERGEN`. A ticker's code is how points and queries
  name it.
- `value_type`: `float`, `int`, `numeric`, `bool` or `text`. `time_axis_mode`: `single` or
  `double`.
- `data_table`, and a dimension's `name`: lower-case letters, digits and underscores, starting with
  a letter. A dimension is never named `series_id`, `ref_ts`, `issue_ts` or `value`, and a data
  table never `ticker`, `ticker_dimension`, `series`, `series_entity` or `alembic_version`.
- `kind`: `entity`, with the code of an entity type of the catalog in `entity_type`, or `value`,
  with `entity_type` empty.
- `default`: the value every existing series takes when `combupy apply` appends the dimension to a
  ticker that has series, which then needs one: an entity's key for an entity dimension, as
  references are in dataset files, and any text for a value dimension.

## Example

Two tickers, for the catalog of the combupy-modeling skill's examples: hourly power generation by
plant, fuel and scenario, and a solar forecast whose runs each keep their own `issue_ts`.

`data/tickers.tsv`:

```tsv
code	name	description	unit	value_type	time_axis_mode	data_table
FPOWERGEN	Power generation	Hourly generation by plant, fuel and scenario	MWh	float	single	generation
FSOLARFC	Solar forecast	Hourly solar generation, as each forecast run gives it	MWh	float	double	solar_forecast
```

`data/ticker_dimensions.tsv`:

```tsv
ticker	name	kind	entity_type	default
FPOWERGEN	power_plant	entity	plant	
FPOWERGEN	fuel	value		
FPOWERGEN	scenario	value		
FSOLARFC	power_plant	entity	plant	
```

To add a dimension, append its row after the ticker's last one. On a ticker with series, give it a
default: this row adds a `source` dimension to FPOWERGEN, which every existing series takes as
`cen`.

```tsv
FPOWERGEN	source	value		cen
```

## From Python

The same tickers, created from Python, as a loader that makes its own tickers does:

```python
from combupy.timeseries import EntityDimension, Ticker, ValueDimension, create_ticker

create_ticker(
    Ticker(
        "FPOWERGEN",
        "Power generation",
        value_type="float",
        time_axis_mode="single",
        data_table="generation",
        dimensions=[
            EntityDimension("power_plant", "plant"),
            ValueDimension("fuel"),
            ValueDimension("scenario"),
        ],
        description="Hourly generation by plant, fuel and scenario",
        unit="MWh",
    )
)
create_ticker(
    Ticker(
        "FSOLARFC",
        "Solar forecast",
        value_type="float",
        time_axis_mode="double",
        data_table="solar_forecast",
        dimensions=[EntityDimension("power_plant", "plant")],
        unit="MWh",
    )
)
```

An entity dimension takes the entity type's class or its code. The other functions of
`combupy.timeseries`:

| Call | Does |
| --- | --- |
| `get_ticker("FPOWERGEN")` | the ticker's definition |
| `tickers()` | every ticker's definition, by code |
| `update_ticker("FPOWERGEN", unit="GWh")` | changes the fields given: the labels at any time, the frozen ones until the first series |
| `add_dimension("FPOWERGEN", ValueDimension("source"), default="cen")` | appends a dimension, which every existing series takes with the default |
| `delete_ticker("FPOWERGEN", cascade=True)` | deletes the ticker, with its series and points |

A refused change raises `TickerError`, whose `problems` list every reason, and changes nothing.
