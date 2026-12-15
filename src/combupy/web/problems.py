"""Errors as the web application answers them: problem details (RFC 9457), as
`application/problem+json`.

Every error answers a `Problem`: its `type` (`about:blank`, as its status says it all), its
`title` (the status's phrase, such as `Not Found`), its `status`, a `detail` for this occurrence,
and an `errors` list with each problem, so that a caller can fix every one at once. A single
problem is the one item of its `errors`.

A view answers an error by raising `ProblemError`. The routing's own errors become problems too:
404 for a path that no route matches, and 405, with the `Allow` header, for a method the route
doesn't answer. Malformed parameters answer 400, with an item for each that names it in
`parameter` (see `combupy.web.parameters`).

To add a kind of problem: raise `ProblemError` with its status and each problem. To give the
items of `errors` more to say, add a field to `ProblemItem` that is left out when it is None.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from http import HTTPStatus

from pydantic import Field
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response

from combupy.text import listed
from combupy.web.responses import ResponseModel, json_response

PROBLEM_MEDIA_TYPE = "application/problem+json"


class ProblemItem(ResponseModel):
    """One problem with the request."""

    detail: str
    """What is wrong, and how to put it right."""
    parameter: str | None = Field(default=None, exclude_if=lambda value: value is None)
    """The path or query parameter at fault, when the problem is with one. Left out otherwise."""


class Problem(ResponseModel):
    """An error, as a problem details object (RFC 9457), with each problem in `errors`."""

    type: str = "about:blank"
    """A URI reference that identifies the kind of problem: `about:blank` when the status says
    it all."""
    title: str
    """The phrase of the HTTP status, such as `Not Found`."""
    status: int
    """The HTTP status code."""
    detail: str
    """What went wrong with this request."""
    errors: list[ProblemItem]
    """Each problem with the request."""


class ProblemError(Exception):
    """An error a view answers: its HTTP status, what went wrong, and each problem, as text or as
    an item (default: the one `detail` says)."""

    def __init__(
        self,
        status: int,
        detail: str,
        problems: Sequence[str | ProblemItem] = (),
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(detail)
        self.problem = Problem(
            title=HTTPStatus(status).phrase,
            status=status,
            detail=detail,
            errors=[
                problem if isinstance(problem, ProblemItem) else ProblemItem(detail=problem)
                for problem in problems or [detail]
            ],
        )
        self.headers = headers


def problem_response(problem: Problem, headers: Mapping[str, str] | None = None) -> Response:
    """The response that answers `problem`."""
    return json_response(
        problem,
        time_zone="UTC",  # A problem holds no instants.
        status_code=problem.status,
        media_type=PROBLEM_MEDIA_TYPE,
        headers=headers,
    )


async def problem_error(request: Request, error: Exception) -> Response:
    """Answer a view's `ProblemError`."""
    assert isinstance(error, ProblemError)
    return problem_response(error.problem, error.headers)


async def http_error(request: Request, error: Exception) -> Response:
    """Answer an HTTP error that Starlette raises (its routing's) or a view raises."""
    assert isinstance(error, HTTPException)
    detail = error.detail
    if detail == HTTPStatus(error.status_code).phrase:  # Starlette's default: say more.
        detail = _routing_detail(request, error)
    return problem_response(ProblemError(error.status_code, detail).problem, error.headers)


def _routing_detail(request: Request, error: HTTPException) -> str:
    path = request.url.path
    if error.status_code == HTTPStatus.NOT_FOUND:
        return f"no route matches {path}"
    if error.status_code == HTTPStatus.METHOD_NOT_ALLOWED and error.headers:
        allowed = sorted(error.headers["Allow"].split(", "))
        return f"{request.method} is not allowed on {path}, which allows {listed(allowed)}"
    return error.detail


EXCEPTION_HANDLERS = {ProblemError: problem_error, HTTPException: http_error}
"""The application's handlers of errors, by class: each answers a problem."""
