"""What routes answer: JSON bodies, and the Pydantic models that describe them.

A route's answer is a `ResponseModel` (or a `Page` of them), which the route declares as its
response model, so that the OpenAPI document describes what the route answers. `json_response`
writes a model, or any value JSON can hold once converted, as a JSON body:

- compact UTF-8 (`{"a":1}`), as Starlette writes JSON;
- instants as ISO 8601 timestamps with the offset of a time zone, dates as ISO dates;
- decimals as strings, so that they keep every digit;
- a float's NaN and infinities as the strings `NaN`, `Infinity` and `-Infinity`, as a decimal's
  are, since JSON has no such numbers;
- a `combupy.periods.Period` as `{"from": ..., "to": ...}`, null for an open end.

Those are the conversions of `combupy show --json` (`combupy.json_values.json_value`), so that
the API and the command line write values alike.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, GetJsonSchemaHandler, WithJsonSchema
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import core_schema
from starlette.responses import Response

from combupy.json_values import json_value

JSON_MEDIA_TYPE = "application/json"


class ResponseModel(BaseModel):
    """The base of the models routes answer. Each field's docstring is its description in the
    OpenAPI document, and a model can be read from the attributes of an object of the Python
    API (`Model.model_validate(obj)`)."""

    model_config = ConfigDict(use_attribute_docstrings=True, from_attributes=True, frozen=True)


class Described:
    """The marker of an alias of the Python API's, such as `combupy.timeseries.ValueType`, that
    gives its schema in the OpenAPI document a description: `Annotated[Alias, Described(text)]`,
    so that the web layer describes the alias rather than copies it."""

    def __init__(self, description: str) -> None:
        self.description = description

    def __get_pydantic_json_schema__(
        self, schema: core_schema.CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        json_schema = handler(schema)
        handler.resolve_ref_schema(json_schema)["description"] = self.description
        return json_schema


type JsonValue = Annotated[
    Any,
    WithJsonSchema(
        {
            "type": ["string", "number", "boolean", "null"],
            "description": "A value, as JSON writes it: a number, a boolean or null; a string for"
            " text, and for a `numeric` value, to keep every digit; an ISO date, or an ISO 8601"
            " timestamp with the offset of the answer's time zone; a code's code, and the key of"
            " the entity a reference names. A float's NaN and infinities are the strings `NaN`,"
            " `Infinity` and `-Infinity`.",
        }
    ),
]
"""A value of any type, such as an attribute's, a relation column's or a point's, as
`json_response` writes it, which the OpenAPI document describes once."""


class Period(ResponseModel):
    """A half-open period `[from, to)`, such as an entity's lifetime or a version's validity
    period."""

    start: datetime | None = Field(serialization_alias="from")
    """When it starts, or null when it has no start."""
    end: datetime | None = Field(serialization_alias="to")
    """When it ends (the instant itself is outside it), or null when it holds until further
    notice."""


class StatedVersion(ResponseModel):
    """A version of a fact, as one dataset states it, over its validity period."""

    dataset: str
    """The key of the dataset that states it, such as `cl.curated`."""
    priority: int
    """The dataset's priority: when datasets disagree, readers see the dataset with the lowest
    priority number, and ties go to the dataset key that sorts first."""
    valid: Period
    """Its validity period."""


class Page[T](ResponseModel):
    """One page of a list: its results, and where the next page is."""

    results: list[T]
    """The results on this page."""
    next: str | None
    """The URL of the next page, or null on the last page."""


def json_body(content: object, time_zone: str) -> bytes:
    """`content` (a model, or a value JSON can hold once converted) as a JSON body, its instants
    in `time_zone`."""
    if isinstance(content, BaseModel):
        content = content.model_dump(mode="python", by_alias=True)
    value = json_value(content, time_zone)
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def json_response(
    content: object,
    *,
    time_zone: str,
    status_code: int = 200,
    media_type: str = JSON_MEDIA_TYPE,
    headers: Mapping[str, str] | None = None,
) -> Response:
    """A response with `content` as its JSON body, its instants in `time_zone`."""
    return Response(json_body(content, time_zone), status_code, headers, media_type)
