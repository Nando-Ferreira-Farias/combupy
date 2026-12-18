"""Lists, page by page: an opaque keyset cursor, a limit, and the URL of the next page.

A list orders its results by a numeric id, such as the entities' ids, or, for results that have
none, by a composite key, such as a relation's versions (`combupy.relations.position`). A page
holds the first `limit` results after the cursor's position (from the first result when there is
no cursor), and its `next` is the URL of the next page: the request's URL, with the cursor of its
last result and the parameters the read was pinned to (see
`combupy.web.parameters.Parameters.pinned`), or null on the last page. Walking `next` to the end
gives every result once, in the list's order. `limit` is API_PAGE_LIMIT by default, and at most
API_MAX_PAGE_LIMIT.

To page a list, give its parameters model `PageParameters` among its bases, read the first
`limit + 1` results after `after` (all of them when it is None) in id order, and let `paged` cut
them to a page::

    read = entities(code).as_of(parameters.as_of).order_by("id")
    if parameters.after is not None:
        read = read.filter(id__gt=parameters.after)
    results, next = parameters.paged(request, read[: parameters.limit + 1], lambda e: e.id)

A list ordered by a composite key gives its parameters model `KeysetPageParameters` instead, whose
`after` holds the key's values, and `from_cursor` reads after them, answering 400 when they aren't
a position of its results.
"""

from __future__ import annotations

import base64
import binascii
import json
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Annotated, Any

from pydantic import BeforeValidator, Field, WithJsonSchema
from starlette.requests import Request

from combupy.conf import digits
from combupy.registry import current
from combupy.schema.tables import BIGINT
from combupy.web.parameters import (
    Parameters,
    malformed_parameter,
    parameter_error,
    read_with,
)

type Key = tuple[int | str, ...]
"""The values of a composite key, which orders a list whose results have no numeric id."""
type Position = int | Key
"""Where a result stands in a list's order: its numeric id, or its composite key's values."""


def cursor(position: Position) -> str:
    """The cursor of the results after `position` in a list's order: opaque text, safe in a URL."""
    values = list(position) if isinstance(position, tuple) else [position]
    text = json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(text).decode().rstrip("=")


def read_cursor(cursor: str) -> int:
    """The numeric id that `cursor` holds, which the database can hold. Raises ValueError when it
    isn't a cursor."""
    match _decoded(cursor):
        case [int() as after] if not isinstance(after, bool) and after in BIGINT:
            return after
    raise not_a_cursor(cursor)


def read_key_cursor(cursor: str) -> Key:
    """The composite key's values that `cursor` holds. Raises ValueError when it isn't a cursor.

    The values are only shaped like a key's: the list's read checks them against its order.
    """
    match _decoded(cursor):
        case [*values]:
            key = tuple(v for v in values if isinstance(v, int | str) and not isinstance(v, bool))
            if key and len(key) == len(values):
                return key
    raise not_a_cursor(cursor)


def not_a_cursor(cursor: str) -> ValueError:
    """The error of a `cursor` that isn't one of the list's."""
    return ValueError(f"{cursor!r} is not a cursor: use the next URL of the page before")


def _decoded(cursor: str) -> object:
    """What `cursor` holds, or None when it holds nothing."""
    try:
        decoded: object = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
    except (ValueError, binascii.Error):
        return None
    return decoded


def _limit(value: Any) -> Any:
    maximum = current().settings.API_MAX_PAGE_LIMIT
    if isinstance(value, str):
        value = digits(value)
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= maximum:
        raise parameter_error(f"{value!r} is not a whole number from 1 to {maximum}")
    return value


def _limit_schema(schema: dict[str, Any]) -> None:
    """The limit's minimum, maximum and default, as the project's settings have them."""
    settings = current().settings
    schema.update(minimum=1, maximum=settings.API_MAX_PAGE_LIMIT, default=settings.API_PAGE_LIMIT)


Limit = Annotated[int, BeforeValidator(_limit)]
"""A page's `limit`, at most API_MAX_PAGE_LIMIT. (Not a `type` alias: Pydantic would make it a
component of its own, which a parameter can't refer to.)"""


def _limit_field() -> Any:
    """The `limit` field: API_PAGE_LIMIT by default, with the settings' bounds in its schema."""
    return Field(
        default_factory=lambda: current().settings.API_PAGE_LIMIT,
        json_schema_extra=_limit_schema,
    )


class _PagingParameters(Parameters):
    """What the parameters of every list do with `limit`: cut what a read found to a page."""

    if TYPE_CHECKING:
        limit: int

    def paged[T](
        self, request: Request, found: Sequence[T], position: Callable[[T], Position]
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


class PageParameters(_PagingParameters):
    """The parameters of a list in id order: `cursor`, where its page starts, and `limit`, how
    many results the page holds."""

    after: Annotated[int | None, read_with(read_cursor), WithJsonSchema({"type": "string"})] = (
        Field(default=None, alias="cursor")
    )
    """Where the page starts: the cursor that the previous page's `next` URL holds. Default: the
    first page."""
    limit: Limit = _limit_field()
    """The most results the page holds. Default: the project's API_PAGE_LIMIT setting (100
    unless set), and at most its API_MAX_PAGE_LIMIT (1000 unless set)."""


class KeysetPageParameters(_PagingParameters):
    """The parameters of a list in the order of a composite key, for results with no numeric id,
    such as a relation's versions: `cursor`, which holds the key's values, and `limit`."""

    after: Annotated[Key | None, read_with(read_key_cursor), WithJsonSchema({"type": "string"})] = (
        Field(default=None, alias="cursor")
    )
    """Where the page starts: the cursor that the previous page's `next` URL holds. Default: the
    first page."""
    limit: Limit = _limit_field()
    """The most results the page holds. Default: the project's API_PAGE_LIMIT setting (100
    unless set), and at most its API_MAX_PAGE_LIMIT (1000 unless set)."""

    def from_cursor[T](self, request: Request, read: Callable[[Key], T]) -> T:
        """What `read` makes of the cursor's key, which `after` holds, such as a read of the
        results after it. `read` raises ValueError when the key isn't a position in the list's
        order, as the cursor of another list holds: a bad request (400), naming `cursor`."""
        assert self.after is not None, "the request gives no cursor"
        try:
            return read(self.after)
        except ValueError:
            given = request.query_params["cursor"]
            raise malformed_parameter("cursor", str(not_a_cursor(given))) from None
