"""Answering in several formats: a route whose answer is JSON, or another format the caller asks
for, such as CSV.

A route declares the formats it answers in with `combupy.web.routing.route(..., formats=...)`,
the first of them its default, and its view answers in the one `chosen_format` chooses for the
request (a route that declares none answers JSON alone, `JSON_ONLY`):

- the one that the `format` query parameter names, such as `format=csv`;
- else the one the `Accept` header prefers, by its media type: the one of the highest quality
  (`q`), then the one named most precisely (`text/csv` before `text/*`, before `*/*`), then the
  one named first;
- else, with no `Accept` header, the first.

A format may need a package that an extra of combupy installs, such as pyarrow for Arrow
(`combupy[arrow]`): the `Accept` header then chooses among the formats whose package is
installed. A format that isn't one of the route's, or whose package is missing when the `format`
parameter names it or the `Accept` header accepts no other, is not acceptable (406): the problem
names the supported formats, or the extra to install. A route of JSON alone checks the request's
format once its view has answered, so that the request's other problems come first.

The OpenAPI document lists each format's media type among the route's answers (with the response
model's schema for JSON's), the headers its answers have, and the `format` parameter, on the
routes that declare formats. A web page
on an allowed origin may read those headers (CORS).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from http import HTTPStatus

from starlette.requests import Request

from combupy.extras import missing_packages, needs
from combupy.text import listed
from combupy.web.parameters import FORMAT_PARAMETER, given_more_than_once, malformed_parameter
from combupy.web.problems import ProblemError, ProblemItem
from combupy.web.responses import JSON_MEDIA_TYPE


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
        if self.package is None or not missing_packages({self.package: self.package}):
            return None
        return needs(f"the {self.name} format", [self.package], str(self.extra))


JSON_ONLY = (Format("json", JSON_MEDIA_TYPE),)
"""The formats of a route that declares none: JSON alone, which a request may ask for by name or
media type, and no other."""


def chosen_format[F: Format](formats: Sequence[F], request: Request) -> F:
    """The format of `formats` to answer `request` in: the one its `format` parameter names, or
    else the one its `Accept` header prefers among those whose package is installed, or else the
    first.

    Raises a 406 `ProblemError`, naming the supported formats, if the `format` parameter names
    none of them, or the `Accept` header asks for none of them, and one naming the extra to
    install if the format asked for needs a package that is missing. Raises a 400 one if the
    `format` parameter is given more than once."""
    requested = request.query_params.getlist(FORMAT_PARAMETER)
    if len(requested) > 1:
        raise malformed_parameter(FORMAT_PARAMETER, given_more_than_once(requested))
    if requested:
        return _named(formats, requested[0])
    accept = request.headers.get("accept")
    return _accepted(formats, accept) if accept else formats[0]


def _named[F: Format](formats: Sequence[F], requested: str) -> F:
    """The format of `formats` that the `format` parameter names `requested`."""
    names = [format.name for format in formats]
    if requested not in names:
        supported = listed(names, "or")
        raise ProblemError(
            HTTPStatus.NOT_ACCEPTABLE,
            f"the format {requested!r} isn't supported: ask for {supported}",
            [_item(f"{requested!r} is not {supported}")],
        )
    format = formats[names.index(requested)]
    if missing := format.missing():
        raise ProblemError(HTTPStatus.NOT_ACCEPTABLE, missing, [_item(missing)])
    return format


def _item(text: str) -> ProblemItem:
    """The problem `text` with the `format` parameter."""
    return ProblemItem(detail=f"{FORMAT_PARAMETER}: {text}", parameter=FORMAT_PARAMETER)


def _accepted[F: Format](formats: Sequence[F], accept: str) -> F:
    """The format of `formats` that `accept`, an `Accept` header, prefers, among those whose
    package is installed."""
    preferred = sorted(
        (preference, position)
        for position, format in enumerate(formats)
        if (preference := _preference(format.media_type, accept)) is not None
    )
    if not preferred:
        media_types = listed([format.media_type for format in formats], "or")
        raise ProblemError(
            HTTPStatus.NOT_ACCEPTABLE,
            f"the Accept header asks for no supported media type: ask for {media_types}",
        )
    installed = [formats[position] for _, position in preferred if not formats[position].missing()]
    if not installed:
        raise ProblemError(HTTPStatus.NOT_ACCEPTABLE, str(formats[preferred[0][1]].missing()))
    return installed[0]


type Preference = tuple[float, int, int]
"""How much an `Accept` header prefers a media type, the most preferred least: its quality and how
precisely the header names it, both negated, then where the header names it."""


def _preference(media_type: str, accept: str) -> Preference | None:
    """How much `accept`, an `Accept` header, prefers `media_type`, as its media range that names
    the type most precisely says, or None if none of its ranges names it, or that one says that
    the type isn't acceptable (`q=0`)."""
    kind, subtype = media_type.split("/")
    precisions = {(kind, subtype): 2, (kind, "*"): 1, ("*", "*"): 0}
    found: tuple[int, float, int] | None = None
    for place, part in enumerate(accept.split(",")):
        media_range, *parameters = part.split(";")
        their_kind, _, their_subtype = media_range.strip().lower().partition("/")
        precision = precisions.get((their_kind, their_subtype))
        if precision is not None and (found is None or precision > found[0]):
            found = (precision, _quality(parameters), place)
    if found is None or found[1] == 0:
        return None
    precision, quality, place = found
    return (-quality, -precision, place)


QUALITY = re.compile(r"0(\.[0-9]{0,3})?|1(\.0{0,3})?")
"""A media range's quality, as RFC 9110 writes it: from 0 to 1, with three decimals at most."""


def _quality(parameters: Sequence[str]) -> float:
    """The quality that a media range's `parameters` give it: its `q`, or 1 without one, or 0
    when its `q` can't be read."""
    for parameter in parameters:
        name, _, value = parameter.partition("=")
        if name.strip().lower() == "q":
            value = value.strip()
            return float(value) if QUALITY.fullmatch(value) else 0.0
    return 1.0
