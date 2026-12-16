"""Answering in several formats: a route whose answer is JSON, or another format the caller asks
for, such as CSV.

A route declares the formats it answers in with `combupy.web.routing.route(..., formats=...)`,
the first of them its default, and its view answers in the one `chosen_format` chooses for the
request:

- the one that the `format` query parameter names, such as `format=csv`;
- else the one the `Accept` header prefers, by its media type: the one of the highest quality
  (`q`), then the one named most precisely (`text/csv` before `text/*`, before `*/*`), then the
  one named first;
- else, with no `Accept` header, the first.

The OpenAPI document lists each format's media type among the route's answers, and the `format`
parameter.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from http import HTTPStatus
from importlib import import_module

from starlette.requests import Request

from combupy.text import listed
from combupy.web.problems import ProblemError, ProblemItem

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
    package: str | None = None
    """The package it needs, by the name it is imported by, or None when it needs none."""
    extra: str | None = None
    """The extra of combupy that installs `package`, such as `combupy[arrow]`."""

    def missing(self) -> str | None:
        """What is missing for answering in it, or None when nothing is."""
        if self.package is None:
            return None
        try:
            import_module(self.package)
        except ImportError:
            return (
                f"the {self.name} format needs {self.package}, which is missing: install"
                f" {self.extra}"
            )
        return None


def chosen_format(formats: Sequence[Format], request: Request) -> Format:
    """The format of `formats` to answer `request` in: the one its `format` parameter names, or
    else the one its `Accept` header prefers, or else the first.

    The `Accept` header chooses among the formats whose package is installed. Raises a 406
    `ProblemError`, naming the supported formats, if the `format` parameter names none of them,
    or the `Accept` header asks for none of them, and one naming the extra to install if the
    format asked for needs a package that is missing."""
    names = [format.name for format in formats]
    requested = request.query_params.get(FORMAT_PARAMETER)
    if requested is not None:
        if requested not in names:
            raise ProblemError(
                HTTPStatus.NOT_ACCEPTABLE,
                f"the format {requested!r} isn't supported: ask for {listed(names, 'or')}",
                [
                    ProblemItem(
                        detail=f"{FORMAT_PARAMETER}: {requested!r} is not {listed(names, 'or')}",
                        parameter=FORMAT_PARAMETER,
                    )
                ],
            )
        format = formats[names.index(requested)]
        if missing := format.missing():
            item = ProblemItem(detail=f"{FORMAT_PARAMETER}: {missing}", parameter=FORMAT_PARAMETER)
            raise ProblemError(HTTPStatus.NOT_ACCEPTABLE, missing, [item])
        return format
    accept = request.headers.get("accept")
    if not accept:
        return formats[0]
    preferred = [
        (preference, position)
        for position, format in enumerate(formats)
        if (preference := _preference(format.media_type, accept)) is not None
    ]
    if not preferred:
        media_types = [format.media_type for format in formats]
        raise ProblemError(
            HTTPStatus.NOT_ACCEPTABLE,
            "the Accept header asks for no supported media type: ask for"
            f" {listed(media_types, 'or')}",
        )
    preferred.sort()
    for _, position in preferred:
        if not formats[position].missing():
            return formats[position]
    raise ProblemError(HTTPStatus.NOT_ACCEPTABLE, str(formats[preferred[0][1]].missing()))


type Preference = tuple[float, int, int]
"""How much an `Accept` header prefers a media type, least first: its quality, how precisely the
header names it, and where (each negated, so that the most preferred sorts first)."""


def _preference(media_type: str, accept: str) -> Preference | None:
    """How much `accept`, an `Accept` header, prefers `media_type`: as its media range that names
    the type most precisely says, or None if none of its ranges does, or one says that the type
    isn't acceptable (`q=0`)."""
    kind, subtype = media_type.split("/")
    found: tuple[int, float, int] | None = None
    for place, part in enumerate(accept.split(",")):
        media_range, *parameters = part.split(";")
        their_kind, _, their_subtype = media_range.strip().lower().partition("/")
        if (their_kind, their_subtype) == (kind, subtype):
            precision = 2
        elif (their_kind, their_subtype) == (kind, "*"):
            precision = 1
        elif (their_kind, their_subtype) == ("*", "*"):
            precision = 0
        else:
            continue
        if found is None or precision > found[0]:
            found = (precision, _quality(parameters), place)
    if found is None or found[1] <= 0:
        return None
    precision, quality, place = found
    return (-quality, -precision, place)


def _quality(parameters: Sequence[str]) -> float:
    """The quality that a media range's `parameters` give it: its `q`, or 1."""
    for parameter in parameters:
        name, _, value = parameter.partition("=")
        if name.strip().lower() == "q":
            try:
                return min(max(float(value.strip()), 0.0), 1.0)
            except ValueError:
                return 0.0
    return 1.0
