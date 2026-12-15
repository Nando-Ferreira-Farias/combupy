"""Lists, page by page: an opaque keyset cursor, a limit, and the URL of the next page.

A list orders its results by a numeric id, such as the entities' ids. A page holds the first
`limit` results after the cursor's position (from the first result when there is no cursor), and
its `next` is the URL of the next page: the request's URL, with the cursor of its last result and
the parameters the read was pinned to (see `combupy.web.parameters.Parameters.pinned`), or null
on the last page. Walking `next` to the end gives every result once, in id order. `limit` is
API_PAGE_LIMIT by default, and at most API_MAX_PAGE_LIMIT.

To page a list, give its parameters model `PageParameters` among its bases, read the first
`limit + 1` results after `after` (all of them when it is None) in id order, and let `paged` cut
them to a page::

    read = entities(code).as_of(parameters.as_of).order_by("id")
    if parameters.after is not None:
        read = read.filter(id__gt=parameters.after)
    results, next = parameters.paged(request, read[: parameters.limit + 1], lambda e: e.id)
"""

from __future__ import annotations

import base64
import binascii
import json
from collections.abc import Callable, Sequence
from typing import Annotated, Any

from pydantic import BeforeValidator, Field, WithJsonSchema
from starlette.requests import Request

from combupy.conf import whole_number
from combupy.registry import current
from combupy.web.parameters import Parameters, problem, read_with


def cursor(position: int) -> str:
    """The cursor of the results after `position` in a list's order: opaque text, safe in a URL."""
    text = json.dumps([position], separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(text).decode().rstrip("=")


def read_cursor(cursor: str) -> int:
    """The position that `cursor` holds. Raises ValueError when it isn't a cursor."""
    try:
        decoded = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
    except (ValueError, binascii.Error):
        decoded = None
    match decoded:
        case [int() as after] if not isinstance(after, bool):
            return after
    raise ValueError(f"{cursor!r} is not a cursor: use the next URL of the page before")


def _limit(value: Any) -> Any:
    maximum = current().settings.API_MAX_PAGE_LIMIT
    if isinstance(value, str):
        value = whole_number(value)
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= maximum:
        raise problem(f"{value!r} is not a whole number from 1 to {maximum}")
    return value


def _limit_schema(schema: dict[str, Any]) -> None:
    """The limit's minimum, maximum and default, as the project's settings have them."""
    settings = current().settings
    schema.update(minimum=1, maximum=settings.API_MAX_PAGE_LIMIT, default=settings.API_PAGE_LIMIT)


class PageParameters(Parameters):
    """The parameters of a list: `cursor`, where its page starts, and `limit`, how many results
    the page holds."""

    after: Annotated[int | None, read_with(read_cursor), WithJsonSchema({"type": "string"})] = (
        Field(default=None, alias="cursor")
    )
    """Where the page starts: the cursor that the previous page's `next` URL holds. Default: the
    first page."""
    limit: Annotated[int, BeforeValidator(_limit)] = Field(
        default_factory=lambda: current().settings.API_PAGE_LIMIT,
        json_schema_extra=_limit_schema,
    )
    """The most results the page holds. Default: the project's API_PAGE_LIMIT setting (100
    unless set), and at most its API_MAX_PAGE_LIMIT (1000 unless set)."""

    def paged[T](
        self, request: Request, found: Sequence[T], position: Callable[[T], int]
    ) -> tuple[list[T], str | None]:
        """The results of the page, from the `limit + 1` results (or fewer) `found` after the
        cursor in the list's order, and the URL of the next page, or None on the last page.
        `position` gives a result's position in the order, such as its id."""
        results = list(found[: self.limit])
        if len(found) <= self.limit:
            return results, None
        url = request.url.include_query_params(
            **self.pinned(), cursor=cursor(position(results[-1]))
        )
        return results, str(url)
