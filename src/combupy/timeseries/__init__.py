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

Tickers are data (ADR-0004): they are created at runtime, and the first ticker that names a data
table creates it, as a hypertable in TIMESERIES_SCHEMA. They need TIMESERIES on, and `migrate`
run since.

The modules: `definitions` (what a ticker is, checked without the database), `catalog` (the
tickers as the database holds them, and their locks), `data_tables` (creating and inspecting data
tables) and `tables` (the SQLAlchemy tables).
"""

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

__all__ = [
    "TIME_AXIS_MODES",
    "VALUE_TYPES",
    "Dimension",
    "EntityDimension",
    "Ticker",
    "TickerError",
    "TimeAxisMode",
    "ValueDimension",
    "ValueType",
    "create_ticker",
    "get_ticker",
    "tickers",
    "update_ticker",
]
