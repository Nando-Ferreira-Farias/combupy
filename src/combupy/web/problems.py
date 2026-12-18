"""Errors as the web application answers them: problem details (RFC 9457), as
`application/problem+json`.

Every error answers a `Problem`: its `type` (`about:blank`, as its status says it all), its
`title` (the status's phrase, such as `Not Found`), its `status`, a `detail` for this occurrence,
and an `errors` list with each problem, so that a caller can fix every one at once. A single
problem is the one item of its `errors`.

A view answers an error by raising `ProblemError`. The routing's own errors become problems too:
404 for a path that no route matches, and 405, with the `Allow` header, for a method the route
doesn't answer. Malformed parameters answer 400, with an item for each that names it in
`parameter` (see `combupy.web.parameters`). A problem with a JSON body points at where it is in
`pointer`. A read that waits longer than DATABASE_POOL_TIMEOUT
for a connection to the database gets 503. Any other error is unexpected: `InternalErrors` answers
it as a 500 problem that says only that an internal error happened, or, with the DEBUG setting
on, a `DebugProblem` that also shows the exception and its traceback. Either way, it logs the
error with its traceback on the `combupy.web` logger, for the operator.

A view wraps a read of what the request names in `not_found_if_missing()`, which answers 404 when
the read raises LookupError. To add a kind of problem: raise `ProblemError` with its status and
each problem. To give the
items of `errors` more to say, add a field to `ProblemItem` that is left out when it is None.
"""

from __future__ import annotations

import logging
import traceback
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from http import HTTPStatus

import sqlalchemy as sa
from pydantic import Field
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from combupy.text import listed
from combupy.web.responses import ResponseModel, json_response

PROBLEM_MEDIA_TYPE = "application/problem+json"

logger = logging.getLogger("combupy.web")
"""The web application's logger, where unexpected errors go with their tracebacks."""


class ProblemItem(ResponseModel):
    """One problem with the request."""

    detail: str
    """What is wrong, and how to put it right."""
    parameter: str | None = Field(default=None, exclude_if=lambda value: value is None)
    """The path or query parameter at fault, when the problem is with one. Left out otherwise."""
    pointer: str | None = Field(default=None, exclude_if=lambda value: value is None)
    """Where in the request's JSON body the problem is, when it is with the body: a JSON Pointer
    (RFC 6901), such as `/dimensions/fuel`, or `""` for the whole body. Left out otherwise."""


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


class DebugProblem(Problem):
    """An unexpected error, as the web application answers it with the DEBUG setting on: a
    problem that also shows the exception and its traceback."""

    exception: str
    """The exception, as Python prints it: its class and its message."""
    traceback: list[str]
    """The lines of the exception's traceback, as Python prints it."""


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


@contextmanager
def not_found_if_missing() -> Iterator[None]:
    """Answer 404 when the read within raises LookupError, as a read of something that isn't
    there does, such as an unknown code or id, with the error's message as the detail. Wrap the
    read alone: a KeyError, which is a LookupError, raised anywhere else is a bug, not a request
    for something missing."""
    try:
        yield
    except LookupError as error:
        raise ProblemError(404, str(error)) from None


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


async def busy(request: Request, error: Exception) -> Response:
    """Answer a read that found every connection to the database in use for longer than
    DATABASE_POOL_TIMEOUT."""
    detail = "every connection to the database is in use: try again later"
    return problem_response(ProblemError(HTTPStatus.SERVICE_UNAVAILABLE, detail).problem)


EXCEPTION_HANDLERS = {
    ProblemError: problem_error,
    HTTPException: http_error,
    sa.exc.TimeoutError: busy,
}
"""The application's handlers of errors, by class: each answers a problem."""


INTERNAL_ERROR = "an internal error happened"


class InternalErrors:
    """ASGI middleware that answers an unexpected error, one no handler answers, as a 500 problem,
    which shows the exception and its traceback when `debug` is true.

    Once the answer has started, as a streamed one does with its first part, it can no longer
    be a problem: the error goes on to the server, which cuts the answer short.
    """

    def __init__(self, app: ASGIApp, *, debug: bool) -> None:
        self.app = app
        self.debug = debug

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def sending(message: Message) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, receive, sending)
        except Exception as error:
            if started:
                raise
            request = Request(scope)
            target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
            logger.error(
                "%s answering %s %s", INTERNAL_ERROR, request.method, target, exc_info=error
            )
            await problem_response(self.problem(error))(scope, receive, send)

    def problem(self, error: Exception) -> Problem:
        """The problem that answers the unexpected `error`."""
        problem = ProblemError(HTTPStatus.INTERNAL_SERVER_ERROR, INTERNAL_ERROR).problem
        if not self.debug:
            return problem
        return DebugProblem(
            **problem.model_dump(),
            exception="".join(traceback.format_exception_only(error)).strip(),
            traceback="".join(traceback.format_exception(error)).splitlines(),
        )
