"""Tickers and their series over HTTP: the list of tickers, one ticker's definition, a ticker's
series, filtered by dimension values, and one series' points.

They answer as the Python API reads them (`combupy.timeseries`): a ticker's definition as
`get_ticker` and `tickers` read it, and its series as `series_of` does, each with its id and its
value of each dimension, an entity dimension's being the entity's id. Tickers have no numeric id:
their list is paged in the order of their codes, by code point, as `tickers` reads it
(`combupy.web.paging.KeysetPageParameters`). A ticker's series are paged in id order.

`GET /api/series/{id}/points` reads one series' points, by the series' id: the query of its
ticker that filters each dimension to the series' value (`combupy.timeseries.query_series`), with
the range, `tz` and the issue mode from the query string
(`combupy.web.parameters.IssueParameters`). It answers with
`combupy.web.api.values.points_response`, as the values route does for that query.
"""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import Field, ValidationError, WithJsonSchema
from starlette.requests import Request
from starlette.responses import Response

from combupy import timeseries
from combupy.timeseries.definitions import text_value
from combupy.web.api.entities import entity_id
from combupy.web.api.values import points_response
from combupy.web.encoders import ValueType
from combupy.web.paging import KeysetPageParameters, PageParameters, not_a_cursor
from combupy.web.parameters import (
    IssueParameters,
    Parameters,
    RangeParameters,
    malformed,
    malformed_parameter,
    malformed_parameters,
    read_with,
)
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


class Series(ResponseModel):
    """A series: a ticker with one value chosen for each of its dimensions. Its points form one
    time series."""

    id: int
    """The series' numeric id, which never changes: read its points with it."""
    ticker: str
    """The code of its ticker."""
    dimensions: dict[str, int | str]
    """Its value of each of the ticker's dimensions, by name, in the ticker's order: an entity
    dimension's value is the entity's numeric id, and a value dimension's its text."""


class SeriesPage(Page[Series]):
    """A page of a ticker's series, in id order."""


class SeriesListParameters(PageParameters):
    """The parameters of the list of a ticker's series: the ticker, the dimension values that
    filter its series, `cursor` and `limit`."""

    code: str
    """The ticker's code, such as `FPOWERGEN`."""
    dimensions: dict[str, str] = Field(default_factory=dict)
    """The values that filter the series, written as one query parameter for each dimension,
    named after it, such as `fuel=diesel&power_plant=12`: only the series with each value are
    listed. An entity dimension's value is an entity's numeric id. Every query parameter but
    `cursor` and `limit` filters a dimension."""

    @classmethod
    def from_request(cls, request: Request) -> Self:
        """The parameters of `request`, read: each query parameter but those of a page is a
        dimension's value. Raises `combupy.web.problems.ProblemError`, which answers 400, when
        any is malformed."""
        paging = {"cursor", "limit"}
        dimensions = {
            name: value for name, value in request.query_params.items() if name not in paging
        }
        try:
            return cls.model_validate(
                {**request.query_params, **request.path_params, "dimensions": dimensions}
            )
        except ValidationError as error:
            raise malformed(error) from None


def list_series(request: Request) -> SeriesPage:
    """A ticker's series, each with its id and its value of each dimension, in id order: every
    one, or only those with the dimension values that the other query parameters give, one for
    each dimension they name, such as `fuel=diesel`. An entity dimension's value is an entity's
    numeric id.

    An unknown ticker is not found (404). A filter that names a dimension the ticker doesn't
    have, or gives a dimension a value it can't hold, is a bad request (400)."""
    parameters = SeriesListParameters.from_request(request)
    try:
        ticker = timeseries.get_ticker(parameters.code)
        found = timeseries.series_of(
            ticker.code,
            _filters(ticker, parameters.dimensions),
            after=parameters.after,
            limit=parameters.limit + 1,
        )
    except LookupError as error:
        raise ProblemError(404, str(error)) from None
    results, next = parameters.paged(request, found, lambda series: series.id)
    return SeriesPage(results=[Series.model_validate(series) for series in results], next=next)


def _filters(ticker: timeseries.Ticker, given: dict[str, str]) -> dict[str, object]:
    """The dimension values that the query parameters `given` filter the series of `ticker` by,
    by dimension name: an entity dimension's as an entity id. Raises the 400 problem of the
    parameters that name no dimension of the ticker, or give a value the dimension can't
    hold."""
    dimensions = {dimension.name: dimension for dimension in ticker.dimensions}
    values: dict[str, object] = {}
    problems: dict[str, str] = {}
    for name, text in given.items():
        dimension = dimensions.get(name)
        try:
            if dimension is None:
                problems[name] = f"{ticker.code} has no dimension {name}"
            elif isinstance(dimension, timeseries.EntityDimension):
                values[name] = entity_id(text)
            else:
                values[name] = text_value(text)
        except ValueError as error:
            problems[name] = str(error)
    if problems:
        raise malformed_parameters(problems)
    return values


def series_id(text: str) -> int:
    """The series id `text` writes. Raises ValueError when it writes none."""
    if not text.isascii() or not text.isdigit():
        raise ValueError(f"{text!r} is not a series id, which is a whole number")
    return int(text)


SeriesId = Annotated[int, read_with(series_id), WithJsonSchema({"type": "integer"})]
"""A series' numeric id, as a path parameter. (Not a `type` alias: Pydantic would make it a
component of its own, which a parameter can't refer to.)"""


class SeriesPointsParameters(IssueParameters, RangeParameters):
    """The parameters of a read of one series' points: the series, by its id, the `ref_ts` range,
    the time zone, and on a double-axis ticker the issue mode."""

    id: SeriesId
    """The series' numeric id, as the list of its ticker's series gives it."""


def read_series_points(request: Request) -> Response:
    """One series' points, by the series' id, as a query of its ticker that filters each
    dimension to the series' value reads them: the answer is the values route's for that query.

    The query string gives the `ref_ts` range (`from`, `until`, `until_inclusive`), the time zone
    (`tz`) and, on a double-axis ticker, the issue mode: `known_at` (an instant), `issued_at` (an
    instant) or `issue` (`all`, or `known_at` to read known at now), at most one of them.
    Without one, a double-axis ticker's points are read known at now. The answer is JSON, CSV,
    Arrow or Parquet, as the `format` parameter or the `Accept` header chooses.

    The answer is streamed as the points are read. Every error is answered before it starts. An
    unknown series is not found (404). A malformed parameter, or more than one issue mode, is a
    bad request (400). An issue mode on a single-axis ticker is refused (422). A format that
    isn't supported, or whose package isn't installed, is not acceptable (406). A read of more
    rows than the point cap, the project's API_MAX_POINTS, is refused as too large (413), with
    its row count and the cap: narrow its range."""
    parameters = SeriesPointsParameters.from_request(request)
    try:
        read = timeseries.query_series(parameters.id, time_zone=parameters.tz)
    except LookupError as error:
        raise ProblemError(404, str(error)) from None
    read = read.range(
        parameters.from_, parameters.until, until_inclusive=parameters.until_inclusive
    )
    query = _with_issue_mode(read, parameters).model
    return points_response(query, request, too_large="narrow its range")


def _with_issue_mode(
    read: timeseries.QueryBuilder, parameters: IssueParameters
) -> timeseries.QueryBuilder:
    """`read`, with the issue mode that `parameters` state, if any."""
    if parameters.issue == "all":
        return read.all_issues()
    if parameters.issue == "known_at":
        return read.known_at()
    if parameters.known_at is not None:
        return read.known_at(parameters.known_at)
    if parameters.issued_at is not None:
        return read.issued_at(parameters.issued_at)
    return read
