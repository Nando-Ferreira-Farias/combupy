"""Querying a ticker over HTTP: `POST /api/tickers/{code}/values` runs any query of the query model
(`combupy.timeseries.query_model`), as `read_points` does, and answers its points as JSON, CSV,
Arrow or Parquet.

The request splits the query in three: the path gives the ticker, the query string the `ref_ts`
range and the time zone (`from`, `until`, `until_inclusive` and `tz`), and the JSON body the rest
of the query model's JSON form: the dimension operations, the issue mode and resample
(`QueryBody`). They are merged into one `Query`, which is read and checked as in Python.

An invalid query is one 422 problem that lists every problem: the fields the body can't state,
then either the query model's validation errors, each pointing where it is in the body
(`ProblemItem.pointer`), with the dimensions that the body leaves out or that the ticker lacks
(`dimension_problems`, which needs only their names), or the problems of the query against the
ticker's definition (`Query.problems`, and the `QueryError` of `read_points`). The query model
checks the rest of a query against the ticker only once it has read it, so a body it can't read
gets those problems once its own are fixed.

`points_response` answers the points of a query, here and for one series' points
(`combupy.web.api.tickers`): streamed, a batch of records at a time, as `read_batches` reads them
in Python, in the format that the `format` parameter or the `Accept` header chooses
(`combupy.web.formats`) among `combupy.web.encoders.FORMATS`. Once the answer has started, an error
can no longer be a problem, so every check is made before: the query against the ticker's
definition, the clashes of pivoted columns, the format, and the point cap, API_MAX_POINTS: the
read counts its rows first, and a query that reads more is refused (413). The read takes its
connection from the pool before the answer starts too, so that a busy pool still answers 503.

A route that answers points takes `combupy.web.parameters.RangeParameters` for its range and `tz`,
declares `formats=FORMATS`, and answers with `points_response`, in the threadpool. The values
route's view reads its body, then checks the query and starts the answer in the threadpool.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from http import HTTPStatus
from typing import Any

from pydantic import ConfigDict, ValidationError, create_model
from pydantic_core import ErrorDetails
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import Response

from combupy.registry import current
from combupy.timeseries import Query, QueryError, get_ticker, read_batches
from combupy.timeseries.query_model import dimension_problems
from combupy.web.encoders import BATCH_SIZE, FORMATS
from combupy.web.formats import chosen_format
from combupy.web.parameters import RangeParameters
from combupy.web.problems import ProblemError, ProblemItem, not_found_if_missing

GIVEN_OUTSIDE_THE_BODY = {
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
    if name not in GIVEN_OUTSIDE_THE_BODY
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
    TIME_ZONE, which also reads the range's plain dates and timestamps without an offset. The
    answer is JSON, CSV, Arrow or Parquet, as the `format` parameter or the `Accept` header
    chooses.

    The answer is streamed as the points are read. Every error is answered before it starts. An
    unknown ticker is not found (404). A body that isn't JSON, or a malformed parameter, is a bad
    request (400). An invalid query is refused (422) with each problem in `errors`: a body that
    states `ticker`, `from`, `until`, `until_inclusive` or `time_zone`, which the path and the
    query string give; then a body the query model can't read, each problem pointing where it is
    in the body, with the dimensions that it leaves out or that the ticker lacks, which their
    names alone show (its other problems come once the query model reads it); or else a query
    unfit for the ticker's definition, such as one that leaves a dimension out, names an unknown
    one, reduces a ticker that doesn't hold numbers, gives a single-axis ticker an issue mode,
    selects the entities under an unknown hierarchy or entity, or pivots values into columns
    named alike. A format that isn't supported, or whose package isn't installed, is not
    acceptable (406). A query that reads more rows than the point cap,
    the project's API_MAX_POINTS, is refused as too large (413), with its row count and the cap:
    narrow its range, or resample it."""
    parameters = ValuesParameters.from_request(request)
    body = _json(await request.body())
    return await run_in_threadpool(_answer, parameters, body, request)


def _json(body: bytes) -> object:
    """The JSON value of a request's `body`. Raises a 400 `ProblemError` if it isn't JSON."""
    try:
        return json.loads(body)
    except ValueError as error:
        raise ProblemError(400, NOT_JSON, [f"{NOT_JSON}: {error}"]) from None


NOT_JSON = "the body isn't JSON"


def _answer(parameters: ValuesParameters, body: object, request: Request) -> Response:
    """The answer to `request`, the query of the ticker `parameters.code` that `parameters` and
    `body` state: its points, or a problem."""
    with not_found_if_missing():
        ticker = get_ticker(parameters.code)
    query, problems = _query(parameters, body)
    if query is not None:
        found = query.problems(ticker, current().catalog)
    elif isinstance(body, dict) and isinstance(dimensions := body.get("dimensions", {}), dict):
        found = dimension_problems(ticker, list(dimensions))  # Those found from the names alone.
    else:
        found = []
    problems += [ProblemItem(detail=text) for text in found]
    if query is None or problems:
        raise _refused(ticker.code, problems)
    return points_response(query, request, too_large="narrow its range, or resample it")


def points_response(query: Query, request: Request, *, too_large: str) -> Response:
    """The answer to `request`, which asks for `query`, which must fit its ticker's definition:
    its points, in the format of `combupy.web.encoders.FORMATS` the request chooses, streamed a
    batch of records at a time. Runs in the threadpool.

    Before the answer starts, the format is chosen, and the read is checked, takes its
    connection, and counts its rows. Raises a 406 `ProblemError` if the request asks for a format
    that isn't supported or whose package is missing, a 404 one if the ticker is gone, a 422 one
    for a problem the read finds (an `under` selector's unknown entity, or a clash of pivoted
    columns), and a 413 one if it reads more rows than the point cap, API_MAX_POINTS, whose detail
    ends with `too_large`: what the route's caller can do to read fewer, such as `narrow its
    range`."""
    chosen = chosen_format(FORMATS, request)
    try:
        with not_found_if_missing():  # The ticker was deleted since.
            result = read_batches(query, size=BATCH_SIZE)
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
            f" response may hold (API_MAX_POINTS): {too_large}",
        )
    return chosen.response(result)


def _query(parameters: ValuesParameters, body: object) -> tuple[Query | None, list[ProblemItem]]:
    """The query that the path, the query string and the JSON `body` state, merged, or None if the
    query model can't read it, with the problems of the body.

    A body that states a field the path or the query string gives is a problem, and the query is
    read without it, so that its other problems are found too."""
    if not isinstance(body, dict):
        return None, [ProblemItem(detail=NOT_AN_OBJECT, pointer="")]
    problems = [
        ProblemItem(
            detail=f"{key}: {GIVEN_OUTSIDE_THE_BODY[key]}, so the body can't state it",
            pointer=f"/{key}",
        )
        for key in body
        if key in GIVEN_OUTSIDE_THE_BODY
    ]
    stated = {key: value for key, value in body.items() if key not in GIVEN_OUTSIDE_THE_BODY}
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
