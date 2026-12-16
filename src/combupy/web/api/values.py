"""Querying a ticker over HTTP: `POST /api/tickers/{code}/values` runs any query of the query model
(`combupy.timeseries.query_model`), as `read_points` does, and answers its points as JSON.

The request splits the query in three: the path gives the ticker, the query string the `ref_ts`
range and the time zone (`from`, `until`, `until_inclusive` and `tz`), and the JSON body the rest
of the query model's JSON form: the dimension operations, the issue mode and resample
(`QueryBody`). They are merged into one `Query`, which is read and checked as in Python.

An invalid query is one 422 problem that lists every problem: the fields the body can't state,
then either the query model's validation errors, each pointing where it is in the body
(`ProblemItem.pointer`), or the problems of the query against the ticker's definition
(`Query.problems`, and the `QueryError` of `read_points`). The query model can only check a query
against the ticker once it has read it, so a body it can't read gets those problems first.

`Points` is the answer: the result's column names and records, and the `columns` map of a pivoted
result. It is streamed, a batch of records at a time, as `read_batches` reads them in Python
(`points_response`), so that the answer starts arriving at once, and never sits whole in memory.
Once the answer has started, an error can no longer be a problem, so every check is made before:
the query against the ticker's definition, the clashes of pivoted columns, and the point cap,
API_MAX_POINTS: the read counts its rows first, and a query that reads more is refused (413). The
read takes its connection from the pool before the answer starts too, so that a busy pool still
answers 503.

A route that answers points takes `combupy.web.parameters.RangeParameters` for its range and `tz`,
and answers with `points_response`, in the threadpool. The view reads its body, then checks the
query and starts the answer in the threadpool.

`GET /api/series/{id}/points` reads one series' points, by the series' id: the query of its
ticker that filters each dimension to the series' value (`combupy.timeseries.query_series`), with
the range, `tz` and the issue mode from the query string
(`combupy.web.parameters.IssueParameters`). It answers with `points_response` too, as the values
route does for that query.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from http import HTTPStatus
from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field, ValidationError, WithJsonSchema, create_model
from pydantic_core import ErrorDetails
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import Response, StreamingResponse

from combupy.registry import current
from combupy.timeseries import (
    BatchedResult,
    Query,
    QueryBuilder,
    QueryError,
    get_ticker,
    query_series,
    read_batches,
)
from combupy.web.parameters import IssueParameters, RangeParameters, read_with
from combupy.web.problems import ProblemError, ProblemItem
from combupy.web.responses import JSON_MEDIA_TYPE, ResponseModel, json_body

type ValueType = Annotated[
    Literal["float", "int", "numeric", "bool", "text"],
    Field(
        description="The type of a ticker's values: `float`, `int` (whole numbers), `numeric`"
        " (decimals, which keep every digit), `bool` or `text`."
    ),
]
"""`combupy.timeseries.ValueType`, with its description for the OpenAPI document, which a type
alias has only from a `Field`."""

type Cell = Annotated[
    Any,
    WithJsonSchema(
        {
            "type": ["string", "number", "boolean", "null"],
            "description": "A value of a record: see the records of the points a query reads.",
        }
    ),
]
"""A value of a record, as JSON writes it (see `Points.records`)."""


class Points(ResponseModel):
    """The points a query reads: a table of records, in the long format, or in the wide format if
    the query pivots dimensions."""

    # The records come last: the answer is streamed, and its other fields go first.

    ticker: str
    """The code of the ticker that was read."""
    time_zone: str
    """The query's time zone: the `tz` parameter, or the project's TIME_ZONE. The `ref_ts` and
    `issue_ts` of the records are in it."""
    value_type: ValueType
    """The type of the points' values: the ticker's, or what the query's last aggregation gives:
    `int` for `count`, and for `mean` `float`, or `numeric` on a `numeric` ticker."""
    names: list[str]
    """The names of the columns, in the order of each record's values. In the long format: one
    per dimension left, then `ref_ts`, `issue_ts` when every issue of a double-axis ticker is
    read, and `value`. In the wide format: one per dimension left that isn't pivoted, then
    `ref_ts` (and `issue_ts`), then a column per combination of the pivoted dimensions' values."""
    columns: dict[str, dict[str, str]]
    """In the wide format, the pivoted columns' dimension values: by column name, each pivoted
    dimension's value, by the dimension's name. A column is named after those values, joined by
    `|`. Empty in the long format."""
    records: list[list[Cell]]
    """Each row's values, in the order of `names`, sorted by the dimensions' values, then by
    `ref_ts` (and `issue_ts`). An entity dimension's value is the entity's key; `ref_ts` and
    `issue_ts` are ISO 8601 timestamps with the offset of `time_zone`. A point's value is a
    number, a string for a `numeric` value (to keep every digit) or for `text`, a boolean for
    `bool`, or null for no value, as is a pivoted column without a point in the row. A float's
    NaN and infinities are the strings `NaN`, `Infinity` and `-Infinity`."""

    @classmethod
    def without_records(cls, result: BatchedResult) -> Points:
        """The points of `result`, as the Python API reads them, but their records: what a
        streamed answer writes before them."""
        return cls(
            ticker=result.ticker.code,
            time_zone=result.time_zone,
            value_type=result.value_type,
            names=list(result.names),
            columns={name: dict(values) for name, values in result.columns.items()},
            records=[],
        )


MOVED = {
    "ticker": "the path gives the ticker",
    "from": "the query string gives the range",
    "from_": "the query string gives the range, as from",
    "until": "the query string gives the range",
    "until_inclusive": "the query string gives the range",
    "time_zone": "the query string gives the time zone, as tz",
}
"""The fields of the query model that the path and the query string give, and the body can't
state, by the names the query model reads them by, each with where it comes from instead."""

_BODY_FIELDS: dict[str, Any] = {
    name: (field.annotation, field)
    for name, field in Query.model_fields.items()
    if name not in MOVED
}
"""`Query`'s fields that the body states, each as its type and its field."""

QueryBody = create_model(
    "QueryBody",
    __config__=ConfigDict(extra="forbid", frozen=True, use_attribute_docstrings=True),
    __doc__="""A query of a ticker's points, as the body of the values route: the query model's
    JSON form without `ticker`, `from`, `until`, `until_inclusive` and `time_zone`, which the path
    and the query string give. It states one operation for each of the ticker's dimensions, and
    on a double-axis ticker its issue mode, and may resample the points.""",
    **_BODY_FIELDS,
)
"""The JSON body of the values route, for the OpenAPI document: `Query`'s fields but those the
path and the query string give, so that the two stay in step. The route validates the whole
query as `Query` (see `query_values`)."""


class ValuesParameters(RangeParameters):
    """The parameters of a query of a ticker: the ticker, by its code, and the query's `ref_ts`
    range and time zone."""

    code: str
    """The code of the ticker to read, such as `FPOWERGEN`."""


async def query_values(request: Request) -> Response:
    """The points of a ticker that a query reads, as `read_points` reads them in Python.

    The path names the ticker, the query string gives the `ref_ts` range (`from`, `until`,
    `until_inclusive`) and the time zone (`tz`), and the JSON body the rest of the query: one
    operation for each of the ticker's dimensions, the issue mode of a double-axis ticker, and
    resample. The answer's timestamps are in the query's time zone, `tz` or the project's
    TIME_ZONE, which also reads the range's plain dates and timestamps without an offset.

    The answer is streamed as the points are read. Every error is answered before it starts. An
    unknown ticker is not found (404). A body that isn't JSON, or a malformed parameter, is a bad
    request (400). An invalid query is refused (422) with each problem in `errors`: a body that
    states `ticker`, `from`, `until`, `until_inclusive` or `time_zone`, which the path and the
    query string give; then a body the query model can't read, each problem pointing where it is
    in the body; or else a query unfit for the ticker's definition, such as one that leaves a
    dimension out, names an unknown one, reduces a ticker that doesn't hold numbers, gives a
    single-axis ticker an issue mode, selects the entities under an unknown hierarchy or entity,
    or pivots values into columns named alike. A query that reads more rows than the point cap,
    the project's API_MAX_POINTS, is refused as too large (413), with its row count and the cap:
    narrow its range, or resample it."""
    parameters = ValuesParameters.from_request(request)
    body = _json(await request.body())
    return await run_in_threadpool(_answer, parameters, body)


def _json(body: bytes) -> object:
    """The JSON value of a request's `body`. Raises a 400 `ProblemError` if it isn't JSON."""
    try:
        return json.loads(body)
    except ValueError as error:
        raise ProblemError(400, NOT_JSON, [f"{NOT_JSON}: {error}"]) from None


NOT_JSON = "the body isn't JSON"


def _answer(parameters: ValuesParameters, body: object) -> Response:
    """The answer to the query of the ticker `parameters.code` that `parameters` and `body`
    state: its points, or a problem."""
    try:
        ticker = get_ticker(parameters.code)
    except LookupError as error:
        raise ProblemError(404, str(error)) from None
    query, problems = _query(parameters, body)
    if query is not None:
        problems += [ProblemItem(detail=text) for text in query.problems(ticker, current().catalog)]
    if query is None or problems:
        raise _refused(ticker.code, problems)
    return points_response(query)


BATCH_SIZE = 1000
"""How many records an answer of points reads from the database, and writes, at a time."""


def points_response(query: Query) -> Response:
    """The answer to `query`, which must fit its ticker's definition: its points, streamed as
    `Points` a batch of records at a time. Runs in the threadpool.

    Before the answer starts, the read is checked, takes its connection, and counts its rows.
    Raises a 404 `ProblemError` if the ticker is gone, a 422 one for a problem the read finds
    (an `under` selector's unknown entity, or a clash of pivoted columns), and a 413 one if it
    reads more rows than the point cap, API_MAX_POINTS."""
    try:
        result = read_batches(query, size=BATCH_SIZE)
    except LookupError as error:  # The ticker was deleted since.
        raise ProblemError(404, str(error)) from None
    except QueryError as error:
        raise _refused(
            error.ticker, [ProblemItem(detail=text) for text in error.problems]
        ) from None
    cap = current().settings.API_MAX_POINTS
    if result.rows > cap:
        result.close()
        raise ProblemError(
            HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
            f"the query of {result.ticker.code} reads {result.rows} rows, more than the {cap} a"
            " response may hold (API_MAX_POINTS): narrow its range, or resample it",
        )
    return StreamingResponse(_json_parts(result), media_type=JSON_MEDIA_TYPE)


def _json_parts(result: BatchedResult) -> Iterator[bytes]:
    """The JSON of the `Points` that `result` reads, in parts, as `json_response` writes it: the
    fields before the records, then each batch of records. The read ends with the last part, or
    when the answer is cut short."""
    with result:
        head = json_body(Points.without_records(result), result.time_zone)
        yield head.removesuffix(b"]}")
        separator = b""
        for records in result:
            yield separator + json_body(records, result.time_zone)[1:-1]
            separator = b","
        yield b"]}"


def _query(parameters: ValuesParameters, body: object) -> tuple[Query | None, list[ProblemItem]]:
    """The query that the path, the query string and the JSON `body` state, merged, or None if the
    query model can't read it, with the problems of the body.

    A body that states a field the path or the query string gives is a problem, and the query is
    read without it, so that its other problems are found too."""
    if not isinstance(body, dict):
        return None, [ProblemItem(detail=NOT_AN_OBJECT, pointer="")]
    problems = [
        ProblemItem(detail=f"{key}: {MOVED[key]}, so the body can't state it", pointer=f"/{key}")
        for key in body
        if key in MOVED
    ]
    stated = {key: value for key, value in body.items() if key not in MOVED}
    try:
        query = Query.model_validate(
            {
                **stated,
                "ticker": parameters.code,
                "from": parameters.from_,
                "until": parameters.until,
                "until_inclusive": parameters.until_inclusive,
                "time_zone": parameters.tz,
            }
        )
    except ValidationError as error:
        problems += [_located(failure, stated) for failure in error.errors(include_url=False)]
        return None, problems
    return query, problems


NOT_AN_OBJECT = "the body is a JSON object of the query's dimensions, issue and resample"


def _located(failure: ErrorDetails, body: dict[str, Any]) -> ProblemItem:
    """The problem of the query model's validation `failure` in the JSON `body`, pointing at where
    it is in the body.

    The failure's location may name a form of a union that the body doesn't write, such as an
    issue mode's: only the parts that lead into the body are kept, and the last part, which names
    a field that the body leaves out when one is missing."""
    path: list[str] = []
    value: Any = body
    parts = failure["loc"]
    for i, part in enumerate(parts):
        within = (isinstance(value, dict) and part in value) or (
            isinstance(value, list) and isinstance(part, int) and 0 <= part < len(value)
        )
        if within:
            value = value[part]
        elif not (isinstance(value, dict) and i == len(parts) - 1):
            continue  # A form of a union, which the body doesn't write.
        path.append(str(part))
    pointer = "".join("/" + part.replace("~", "~0").replace("/", "~1") for part in path)
    where = ".".join(path) if path else "the body"
    return ProblemItem(detail=f"{where}: {failure['msg']}", pointer=pointer)


def _refused(code: str, problems: Sequence[ProblemItem]) -> ProblemError:
    """The 422 problem of a query of the ticker `code` refused for `problems`."""
    return ProblemError(422, f"{QueryError.refused.format(ticker=code)} refused", problems)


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
    Without one, a double-axis ticker's points are read known at now.

    The answer is streamed as the points are read. Every error is answered before it starts. An
    unknown series is not found (404). A malformed parameter, or more than one issue mode, is a
    bad request (400). An issue mode on a single-axis ticker is refused (422). A read of more rows
    than the point cap, the project's API_MAX_POINTS, is refused as too large (413), with its row
    count and the cap: narrow its range."""
    parameters = SeriesPointsParameters.from_request(request)
    try:
        read = query_series(parameters.id, time_zone=parameters.tz)
    except LookupError as error:
        raise ProblemError(404, str(error)) from None
    read = read.range(
        parameters.from_, parameters.until, until_inclusive=parameters.until_inclusive
    )
    return points_response(_with_issue_mode(read, parameters).model)


def _with_issue_mode(read: QueryBuilder, parameters: IssueParameters) -> QueryBuilder:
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
