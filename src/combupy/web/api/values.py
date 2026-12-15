"""Querying a ticker over HTTP: `POST /api/tickers/{code}/values` runs any query of the query model
(`combupy.timeseries.query_model`), as `read_points` does, and answers its points as JSON.

The request splits the query in three: the path gives the ticker, the query string the `ref_ts`
range and the time zone (`from`, `until`, `until_inclusive` and `tz`), and the JSON body the rest
of the query model's JSON form: the dimension operations, the issue mode and resample
(`QueryBody`). They are merged into one `Query`, which is read and checked as in Python.

`Points` is the answer: the result's column names and records, and the `columns` map of a pivoted
result. Every route that answers points answers it, from the `QueryResult` that the Python API
reads, with `Points.of`.
"""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field, WithJsonSchema, create_model
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import Response

from combupy.timeseries import Query, QueryResult, read_points
from combupy.web.parameters import RangeParameters
from combupy.web.responses import ResponseModel, json_response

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
    def of(cls, result: QueryResult) -> Points:
        """The points of `result`, as the Python API read them."""
        return cls(
            ticker=result.ticker.code,
            time_zone=result.time_zone,
            value_type=result.value_type,
            names=list(result.names),
            columns={name: dict(values) for name, values in result.columns.items()},
            records=[list(record) for record in result.records],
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

QueryBody = create_model(
    "QueryBody",
    __config__=ConfigDict(extra="forbid", frozen=True, use_attribute_docstrings=True),
    __doc__="""A query of a ticker's points, as the body of the values route: the query model's
    JSON form without `ticker`, `from`, `until`, `until_inclusive` and `time_zone`, which the path
    and the query string give. It states one operation for each of the ticker's dimensions, and
    on a double-axis ticker its issue mode, and may resample the points.""",
    **{
        name: (field.annotation, field)
        for name, field in Query.model_fields.items()
        if name not in MOVED
    },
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
    """The points of a ticker that a query reads, as `read_points` reads them."""
    parameters = ValuesParameters.from_request(request)
    body = json.loads(await request.body())
    query = Query.model_validate(
        {
            **body,
            "ticker": parameters.code,
            "from": parameters.from_,
            "until": parameters.until,
            "until_inclusive": parameters.until_inclusive,
            "time_zone": parameters.tz,
        }
    )
    result = await run_in_threadpool(read_points, query)
    return json_response(Points.of(result), time_zone=result.time_zone)
