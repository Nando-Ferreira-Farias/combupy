"""The query model: what a query of a ticker's points states, as a Pydantic model.

`Query` is the one source of truth for a query's shape. It is parsed from JSON
(`Query.model_validate_json`), or built in Python, by hand or with the builder
(`combupy.timeseries.query`), and both give equal models. Its JSON form is the contract that M3's
HTTP API serves, so the model holds only what JSON holds: strings, integers, booleans, lists and
objects. Instants are ISO strings, read in the query's time zone when they are plain dates or
naive timestamps; an entity is its id (an integer) or its key (a string).

A query states:
- `ticker`, the code of the ticker it reads;
- the `ref_ts` range: `from` (included) and `until` (excluded unless `until_inclusive`), either
  of them open when left out;
- `time_zone`, for plain dates and naive timestamps in the query, and for the result's
  timestamps (default: TIME_ZONE);
- one operation for each of the ticker's dimensions (ADR-0006), in `dimensions`;
- on a double-axis ticker, `issue`, the issue mode: `{"known_at": <instant>}` reads, for each
  series and `ref_ts`, the point with the latest `issue_ts` at or before the instant (left out,
  the query reads known at now); `{"at": <instant>}` reads one `issue_ts`; `"all"` reads every
  issue, with `issue_ts` as a column.

An operation has an object form, named by its key (`{"filter": [...]}`), and may have a shorter
one: a value, or a list of values, is a filter. `_object_form` turns short forms into object
forms before validation, so the model always holds the object form, and a query reads back the
same however it was written.

Parsing checks the query on its own, and raises `pydantic.ValidationError`. `Query.problems`
checks it against the ticker's definition: every dimension stated, none unknown, each operation
fit for its dimension, and no issue mode on a single-axis ticker. Reading a query raises
`QueryError` with those problems.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Discriminator,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    Tag,
    field_validator,
)
from pydantic_core import PydanticCustomError

from combupy.conf import time_zone as known_time_zone
from combupy.periods import PeriodError, instant
from combupy.text import listed
from combupy.timeseries.definitions import Dimension, EntityDimension, Ticker


def _dimension_value(value: Any) -> Any:
    if isinstance(value, bool) or not isinstance(value, int | str):
        raise PydanticCustomError(
            "dimension_value",
            "a dimension's value is text, or an entity's id or key, not {value}",
            {"value": repr(value)},
        )
    return value


type DimensionValue = Annotated[StrictInt | StrictStr, BeforeValidator(_dimension_value)]
"""A dimension's value in a query: text for a value dimension; for an entity dimension, an
entity's id (an integer) or its key (a string)."""


def _readable_instant(value: str) -> str:
    try:
        instant(value, "UTC")
    except PeriodError as error:
        raise PydanticCustomError("instant", str(error)) from None
    return value


type Instant = Annotated[StrictStr, AfterValidator(_readable_instant)]
"""An instant in a query: an ISO timestamp, or a plain date. Plain dates and naive timestamps are
read in the query's time zone."""


class QueryError(ValueError):
    """A query is refused for the ticker it reads. `problems` lists every reason."""

    def __init__(self, ticker: str, problems: Sequence[str]) -> None:
        self.ticker = ticker
        self.problems = list(problems)
        super().__init__(
            f"the query of {ticker} is refused:" + "".join(f"\n  {p}" for p in problems)
        )


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Filter(_Strict):
    """The filter operation: only the series whose value of the dimension is one of `filter`.
    The dimension stays as a column."""

    filter: tuple[DimensionValue, ...] = Field(json_schema_extra={"minItems": 1})
    """The values to keep: one value, or a list of them."""

    @field_validator("filter", mode="before")
    @classmethod
    def _one_or_more(cls, value: Any) -> Any:
        return value if isinstance(value, list | tuple) else [value]

    @field_validator("filter")
    @classmethod
    def _not_empty(cls, value: tuple[DimensionValue, ...]) -> tuple[DimensionValue, ...]:
        if not value:
            raise PydanticCustomError("filter_empty", "a filter needs at least one value")
        return value

    def problems(self, dimension: Dimension, ticker: Ticker) -> list[str]:
        """What makes the operation unfit for `dimension` of `ticker`, if anything."""
        if isinstance(dimension, EntityDimension):
            return []
        numbers = [str(value) for value in self.filter if not isinstance(value, str)]
        if numbers:
            return [
                f"the dimension {dimension.name} holds text, so it can't be filtered by"
                f" {listed(numbers, 'or')}"
            ]
        return []


class KnownAt(_Strict):
    """The known-at issue mode: for each series and `ref_ts`, the point with the latest
    `issue_ts` at or before `known_at`. A query without an issue mode reads a double-axis ticker
    known at now."""

    known_at: Instant
    """The instant the points were known at."""


class IssuedAt(_Strict):
    """The at issue mode: only the points issued at `at`, one run of a forecast."""

    at: Instant
    """The `issue_ts` of the points to read."""


ALL_ISSUES = "all"
"""The all issue mode: every point, with `issue_ts` as a column."""


ISSUE_MODES = ("known_at", "at")
"""The keys that name an issue mode in its object form."""


def _issue_mode(value: Any) -> str | None:
    """Which issue mode `value` is, or None if it is none of them."""
    if isinstance(value, KnownAt):
        return "known_at"
    if isinstance(value, IssuedAt):
        return "at"
    if value == ALL_ISSUES:
        return ALL_ISSUES
    if isinstance(value, dict):
        named = [key for key in ISSUE_MODES if key in value]
        return named[0] if len(named) == 1 else None
    return None


type IssueMode = Annotated[
    Annotated[KnownAt, Tag("known_at")]
    | Annotated[IssuedAt, Tag("at")]
    | Annotated[Literal["all"], Tag(ALL_ISSUES)],
    Discriminator(
        _issue_mode,
        custom_error_type="issue_mode",
        custom_error_message=(
            'an issue mode is "all", or an object that names one of known_at or at'
        ),
    ),
]
"""How a query reads a double-axis ticker's issues: `{"known_at": <instant>}`,
`{"at": <instant>}` or `"all"`."""

type Operation = Filter
"""A dimension operation, in its object form."""

OPERATIONS: tuple[str, ...] = ("filter",)
"""The keys that name an operation in its object form."""


def _object_form(value: Any) -> Any:
    """An operation as its object form, which names the operation by its key."""
    if isinstance(value, BaseModel):
        return value
    if isinstance(value, dict):
        if len([key for key in OPERATIONS if key in value]) != 1:
            raise PydanticCustomError(
                "operation",
                "an operation's object names exactly one of {operations}",
                {"operations": listed(OPERATIONS, "or")},
            )
        return value
    if isinstance(value, str | int | list) and not isinstance(value, bool):
        return {"filter": value}
    raise PydanticCustomError(
        "operation",
        "an operation is a value or a list of values to filter by, or an object that names"
        " one of {operations}",
        {"operations": listed(OPERATIONS, "or")},
    )


class Query(_Strict):
    """A query of a ticker's points: the ticker, a `ref_ts` range, a time zone, and one
    operation for each of the ticker's dimensions."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
    )

    ticker: StrictStr = Field(min_length=1)
    """The code of the ticker to read."""
    from_: StrictStr | None = Field(default=None, alias="from")
    """The first `ref_ts` to read (included), or None for no lower bound. Written `from` in
    JSON."""
    until: StrictStr | None = None
    """The `ref_ts` to read until (excluded), or None for no upper bound."""
    until_inclusive: StrictBool = False
    """Whether `until` itself is read."""
    time_zone: StrictStr | None = None
    """The IANA time zone of plain dates and naive timestamps, and of the result's timestamps,
    or None for TIME_ZONE."""
    dimensions: dict[str, Annotated[Operation, BeforeValidator(_object_form)]] = Field(
        default_factory=dict
    )
    """The operation of each dimension, by the dimension's name."""
    issue: IssueMode | None = None
    """How a double-axis ticker's issues are read, or None for known at now."""

    @field_validator("from_", "until")
    @classmethod
    def _readable_instant(cls, value: str | None) -> str | None:
        return value if value is None else _readable_instant(value)

    @field_validator("time_zone")
    @classmethod
    def _known_time_zone(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                known_time_zone(value)
            except ValueError as error:
                raise PydanticCustomError("time_zone", str(error)) from None
        return value

    def problems(self, ticker: Ticker) -> list[str]:
        """What makes the query unfit for `ticker`'s definition, if anything."""
        found = []
        names = [dimension.name for dimension in ticker.dimensions]
        missing = [name for name in names if name not in self.dimensions]
        unknown = [name for name in self.dimensions if name not in names]
        if missing:
            verb = "has" if len(missing) == 1 else "have"
            found.append(
                f"every dimension needs an operation, and the {_dimensions(missing)} {verb} none"
            )
        if unknown:
            found.append(f"{ticker.code} has no {_dimensions(unknown)}")
        for dimension in ticker.dimensions:
            if (operation := self.dimensions.get(dimension.name)) is not None:
                found.extend(operation.problems(dimension, ticker))
        if self.issue is not None and ticker.time_axis_mode == "single":
            found.append(
                f"{ticker.code} is a single-axis ticker, so a query of it takes no issue mode"
            )
        return found

    def check(self, ticker: Ticker) -> None:
        """Raise `QueryError` unless the query fits `ticker`'s definition."""
        if found := self.problems(ticker):
            raise QueryError(self.ticker, found)


def _dimensions(names: Sequence[str]) -> str:
    """`dimension a`, or `dimensions a and b`."""
    return f"dimension{'s' if len(names) > 1 else ''} {listed(names)}"
