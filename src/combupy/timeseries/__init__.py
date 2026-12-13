"""Time series: tickers, their series and points, on TimescaleDB (`combupy[timeseries]`)::

    from combupy.timeseries import EntityDimension, Ticker, ValueDimension, create_ticker

    create_ticker(
        Ticker(
            "FPOWERGEN",
            "Power generation",
            value_type="float",
            time_axis_mode="single",
            data_table="generation",
            dimensions=[EntityDimension("power_plant", Site), ValueDimension("fuel")],
            unit="MWh",
        )
    )
    get_ticker("FPOWERGEN")                       # its definition
    tickers()                                     # every ticker's, by code
    update_ticker("FPOWERGEN", unit="GWh")        # new labels

    write_points("FPOWERGEN", [                   # rows in long format
        {"power_plant": "cl.site.s", "fuel": "diesel", "ref_ts": "2026-01-01T00:00", "value": 9.5},
    ])
    write_points("FPOWERGEN", frame)              # or a pandas or polars DataFrame of them
    query("FPOWERGEN").range("2026-01-01", "2026-02-01").filter(
        power_plant="cl.site.s", fuel=["diesel", "fuel_oil"]
    ).rows()                                      # one operation per dimension
    read_points(Query.model_validate_json(text))  # the same query, as JSON
    query("FPOWERGEN").filter(...).read().to_pandas()  # or .to_polars()

Tickers are data (ADR-0004): they are created at runtime, and the first ticker that names a data
table creates it, as a hypertable in TIMESERIES_SCHEMA. They need TIMESERIES on, and `migrate`
run since.

The modules: `definitions` (what a ticker is, checked without the database), `catalog` (the
tickers as the database holds them, and their locks), `data_tables` (creating and inspecting data
tables), `tables` (the SQLAlchemy tables), `points` (the point writer), `query_model` (the query
model), `builder` (the Python builder of queries), `compiler` (queries as SQL), `reads`
(running queries, and their results) and `frames` (pandas and polars DataFrames, in and out).
"""

from combupy.timeseries.builder import QueryBuilder, query
from combupy.timeseries.catalog import create_ticker, get_ticker, tickers, update_ticker
from combupy.timeseries.definitions import (
    TIME_AXIS_MODES,
    VALUE_TYPES,
    Dimension,
    EntityDimension,
    Ticker,
    TickerError,
    TimeAxisMode,
    ValueDimension,
    ValueType,
)
from combupy.timeseries.points import PointError, write_points
from combupy.timeseries.query_model import (
    AGGREGATIONS,
    Aggregation,
    Filter,
    IssuedAt,
    Keep,
    KnownAt,
    Operation,
    Pivot,
    Query,
    QueryError,
    Reduce,
    Resample,
    Values,
)
from combupy.timeseries.reads import QueryResult, read_points

__all__ = [
    "AGGREGATIONS",
    "TIME_AXIS_MODES",
    "VALUE_TYPES",
    "Aggregation",
    "Dimension",
    "EntityDimension",
    "Filter",
    "IssuedAt",
    "Keep",
    "KnownAt",
    "Operation",
    "Pivot",
    "PointError",
    "Query",
    "QueryBuilder",
    "QueryError",
    "QueryResult",
    "Reduce",
    "Resample",
    "Ticker",
    "TickerError",
    "TimeAxisMode",
    "ValueDimension",
    "ValueType",
    "Values",
    "create_ticker",
    "get_ticker",
    "query",
    "read_points",
    "tickers",
    "update_ticker",
    "write_points",
]
