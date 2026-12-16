"""Tickers and their series over HTTP: the list of tickers, one ticker's definition, and a ticker's
series, filtered by dimension values.

They answer as the Python API reads them (`combupy.timeseries`): a ticker's definition as
`get_ticker` and `tickers` read it, and its series as `series_of` does, each with its id and its
value of each dimension, an entity dimension's being the entity's id. Tickers have no numeric id:
their list is paged in the order of their codes, by code point, as `tickers` reads it
(`combupy.web.paging.KeysetPageParameters`). A ticker's series are paged in id order.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field
from starlette.requests import Request

from combupy import timeseries
from combupy.web.api.values import ValueType
from combupy.web.paging import KeysetPageParameters, not_a_cursor
from combupy.web.parameters import Parameters, malformed_parameter
from combupy.web.problems import ProblemError
from combupy.web.responses import Page, ResponseModel

type TimeAxisMode = Annotated[
    Literal["single", "double"],
    Field(
        description="Whether a ticker's points carry `ref_ts` only (`single`), or `ref_ts` and"
        " `issue_ts` (`double`), such as a forecast's runs or a figure's revisions."
    ),
]
"""`combupy.timeseries.TimeAxisMode`, with its description for the OpenAPI document."""

type DimensionKind = Annotated[
    Literal["entity", "value"],
    Field(
        description="What a dimension's values are: entities of one entity type (`entity`), or"
        " plain text (`value`)."
    ),
]
"""`combupy.timeseries.definitions.DimensionKind`, with its description for the OpenAPI
document."""


class Dimension(ResponseModel):
    """A dimension of a ticker: an axis that tells its series apart, either an entity dimension
    or a value dimension."""

    name: str
    """The dimension's name, such as `power_plant`."""
    kind: DimensionKind
    """Whether it is an entity dimension or a value dimension."""
    entity_type: str | None
    """The code of an entity dimension's entity type, such as `site`: its values are entities of
    that type or of its subtypes. Null for a value dimension."""

    @classmethod
    def of(cls, dimension: timeseries.Dimension) -> Dimension:
        """The dimension, as the Python API read it."""
        entity_type = (
            dimension.entity_type_code
            if isinstance(dimension, timeseries.EntityDimension)
            else None
        )
        return cls(name=dimension.name, kind=dimension.kind, entity_type=entity_type)


class Ticker(ResponseModel):
    """A ticker: a kind of time series, defined by its dimensions, unit, value type and time axis
    mode."""

    code: str
    """The ticker's code, such as `FPOWERGEN`."""
    name: str
    """The ticker's name."""
    value_type: ValueType
    """The type of its points' values."""
    time_axis_mode: TimeAxisMode
    """Whether its points carry `ref_ts` only, or `ref_ts` and `issue_ts`."""
    data_table: str
    """The data table its points are stored in, which tickers with the same value type and time
    axis mode may share."""
    dimensions: list[Dimension]
    """The dimensions that tell its series apart, in order: a query states an operation for each
    of them."""
    description: str
    """What the ticker holds, or empty text."""
    unit: str
    """The unit of its points' values, such as `MWh`, or empty text."""

    @classmethod
    def of(cls, ticker: timeseries.Ticker) -> Ticker:
        """The ticker's definition, as the Python API read it."""
        return cls(
            code=ticker.code,
            name=ticker.name,
            value_type=ticker.value_type,
            time_axis_mode=ticker.time_axis_mode,
            data_table=ticker.data_table,
            dimensions=[Dimension.of(dimension) for dimension in ticker.dimensions],
            description=ticker.description,
            unit=ticker.unit,
        )


class Tickers(Page[Ticker]):
    """A page of the tickers, in the order of their codes, by code point."""


class TickerListParameters(KeysetPageParameters):
    """The parameters of the list of tickers."""


def list_tickers(request: Request) -> Tickers:
    """The tickers, each with its definition, in the order of their codes, by code point (upper
    case before lower case)."""
    parameters = TickerListParameters.from_request(request)
    after = None
    if parameters.after is not None:
        match parameters.after:
            case (str() as code,):
                after = code
            case _:  # The cursor of another list.
                cursor = request.query_params["cursor"]
                raise malformed_parameter("cursor", str(not_a_cursor(cursor)))
    found = timeseries.tickers(after=after, limit=parameters.limit + 1)
    results, next = parameters.paged(request, found, lambda ticker: (ticker.code,))
    return Tickers(results=[Ticker.of(ticker) for ticker in results], next=next)


class TickerParameters(Parameters):
    """The parameters of a read of one ticker, by its code."""

    code: str
    """The ticker's code, such as `FPOWERGEN`."""


def get_ticker(request: Request) -> Ticker:
    """One ticker's definition: its dimensions, unit, value type and time axis mode. An unknown
    ticker is not found (404)."""
    parameters = TickerParameters.from_request(request)
    try:
        return Ticker.of(timeseries.get_ticker(parameters.code))
    except LookupError as error:
        raise ProblemError(404, str(error)) from None
