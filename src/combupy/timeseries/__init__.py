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
    tickers(after="FPOWERGEN", limit=100)         # the next 100, for a page at a time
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
    series_of("FPOWERGEN", {"fuel": "diesel"})    # its diesel series, in id order
    query_series(42).range("2026-01-01", "2026-02-01").rows()  # one series' points, by its id

    add_dimension("FPOWERGEN", ValueDimension("source"), default="cen")  # every series takes cen
    series = {"power_plant": "cl.site.s", "fuel": "diesel", "source": "cen"}
    delete_points("FPOWERGEN", series, "2026-01-01", "2026-01-02")  # its points over a range
    delete_series("FPOWERGEN", series)            # a series, with its points
    delete_ticker("FPOWERGEN", cascade=True)      # a ticker, with its series and points

Tickers are data (ADR-0004): they are created at runtime, and the first ticker that names a data
table creates it, as a hypertable in TIMESERIES_SCHEMA. They need TIMESERIES on, and `migrate`
run since. Once a ticker has series, its code, value type, time axis mode and data table are
frozen, and its dimensions can only be appended.

The modules: `definitions` (what a ticker is, checked without the database), `store` (the
tickers and series as the database holds them, and their locks), `data_tables` (creating and
inspecting data tables), `tables` (the SQLAlchemy tables), `points` (the point writer),
`query_model` (the query model), `builder` (the Python builder of queries), `compiler` (queries as
SQL), `reads` (running queries, and their results) and `frames` (pandas and polars DataFrames, in
and out).
"""

from combupy.timeseries.builder import QueryBuilder, query, query_series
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
    Under,
    Values,
)
from combupy.timeseries.reads import (
    BatchedResult,
    PointCount,
    QueryResult,
    count_points,
    read_batches,
    read_points,
)
from combupy.timeseries.store import (
    Series,
    SeriesError,
    add_dimension,
    create_ticker,
    delete_points,
    delete_series,
    delete_ticker,
    get_ticker,
    series_of,
    tickers,
    update_ticker,
)

__all__ = [
    "AGGREGATIONS",
    "TIME_AXIS_MODES",
    "VALUE_TYPES",
    "Aggregation",
    "BatchedResult",
    "Dimension",
    "EntityDimension",
    "Filter",
    "IssuedAt",
    "Keep",
    "KnownAt",
    "Operation",
    "Pivot",
    "PointCount",
    "PointError",
    "Query",
    "QueryBuilder",
    "QueryError",
    "QueryResult",
    "Reduce",
    "Resample",
    "Series",
    "SeriesError",
    "Ticker",
    "TickerError",
    "TimeAxisMode",
    "Under",
    "ValueDimension",
    "ValueType",
    "Values",
    "add_dimension",
    "count_points",
    "create_ticker",
    "delete_points",
    "delete_series",
    "delete_ticker",
    "get_ticker",
    "query",
    "query_series",
    "read_batches",
    "read_points",
    "series_of",
    "tickers",
    "update_ticker",
    "write_points",
]
