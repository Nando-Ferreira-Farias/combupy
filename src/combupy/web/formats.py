"""Answering in several formats: a route whose answer is JSON, or another format the caller asks
for, such as CSV.

A route declares the formats it answers in with `combupy.web.routing.route(..., formats=...)`,
the first of them its default, and its view answers in the one `chosen_format` chooses: the one
that the `format` query parameter names. The OpenAPI document lists each format's media type
among the route's answers, and the `format` parameter.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from starlette.requests import Request

FORMAT_PARAMETER = "format"
"""The query parameter that names the format of the answer."""


@dataclass(frozen=True)
class Format:
    """A format a route answers in."""

    name: str
    """Its name, as the `format` parameter gives it, such as `csv`."""
    media_type: str
    """Its media type, such as `text/csv`."""
    description: str = ""
    """How the route writes its answer in it, for the OpenAPI document."""
    headers: Mapping[str, str] = field(default_factory=dict)
    """The headers its answers have, each with its description, by name."""


def chosen_format(formats: Sequence[Format], request: Request) -> Format:
    """The format of `formats` to answer `request` in: the one its `format` parameter names, or
    else the first."""
    requested = request.query_params.get(FORMAT_PARAMETER)
    for format in formats:
        if format.name == requested:
            return format
    return formats[0]
