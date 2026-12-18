"""The parameters of a request, from its path and its query string, read and checked.

A route declares the parameters it takes as a `Parameters` model, with
`route(..., parameters=Model)`. Each field is a parameter, named as the path or the query string
names it, and its docstring is the parameter's description in the OpenAPI document. A field that
the route's path names is a path parameter; any other is a query parameter. The view reads them
with `Model.from_request(request)`, which answers 400 when any parameter is malformed, or missing
when the route needs it, with one problem for each, naming it. A query parameter the model
doesn't declare is ignored.

The parameters many routes share are models to inherit from:

- `TimeZoneParameters`: `tz`, the time zone of the response's timestamps;
- `AsOfParameters`: `as_of`, the as-of instant of a registry read, and `tz`, in which it reads
  plain dates and timestamps without an offset;
- `RangeParameters`: `from`, `until` and `until_inclusive`, the `ref_ts` range of a read of
  points, and `tz`, in which the range reads plain dates and timestamps without an offset;
- `IssueParameters`: `issue`, `known_at` and `issued_at`, the issue mode of a read of a
  double-axis ticker's points;
- `combupy.web.paging.PageParameters`: `cursor` and `limit`, which page a list.

For example::

    class EntityParameters(AsOfParameters):
        id: EntityId
        \"\"\"The entity's id.\"\"\"

    def get_entity(request: Request) -> Response:
        parameters = EntityParameters.from_request(request)
        found = entity(parameters.id, parameters.as_of)
        return json_response(Entity.of(found), time_zone=parameters.time_zone)

A view that finds a parameter malformed only once it reads, such as a cursor that reads but isn't
one of its list's, raises `malformed_parameter`'s problem (`malformed_parameters`' for several).

To add a parameter, give the route's model a field. A field whose text needs reading, such as a
number, takes the type `Annotated[T, read_with(read)]`, where `read` turns the parameter's text
into a `T`, or raises ValueError saying what is wrong with it; a numeric id, such as an entity's,
`Annotated[int, NumericId("entity")]`.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, Self
from zoneinfo import ZoneInfo

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    GetCoreSchemaHandler,
    GetJsonSchemaHandler,
    ValidationError,
    ValidationInfo,
    WithJsonSchema,
    field_validator,
)
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import PydanticCustomError, core_schema
from starlette.requests import Request

from combupy import conf
from combupy.periods import PeriodError, instant
from combupy.registry import current
from combupy.text import listed
from combupy.timeseries.query_model import ISSUE_WORDS
from combupy.web.problems import ProblemError, ProblemItem


class Parameters(BaseModel):
    """The base of the models of the parameters routes take. Each field's docstring is its
    description in the OpenAPI document."""

    model_config = ConfigDict(use_attribute_docstrings=True, frozen=True)

    @classmethod
    def from_request(cls, request: Request) -> Self:
        """The parameters of `request`, read.

        Raises `combupy.web.problems.ProblemError`, which answers 400, when any is malformed or
        missing, or given more than once.
        """
        query = request.query_params
        undeclared = next(
            (
                name
                for name, field in cls.model_fields.items()
                if any(isinstance(marker, Undeclared) for marker in field.metadata)
            ),
            None,
        )
        declared = {
            field.alias or name for name, field in cls.model_fields.items() if name != undeclared
        }
        given: dict[str, object] = dict(query)
        if undeclared is not None:
            given[undeclared] = {
                name: value for name, value in query.items() if Undeclared.holds(name, declared)
            }
        problems = {
            name: given_more_than_once(values)
            for name in query
            if len(values := query.getlist(name)) > 1
            and (name in declared or (undeclared is not None and Undeclared.holds(name, declared)))
        }
        try:
            parameters = cls.model_validate({**given, **request.path_params})
        except ValidationError as error:
            raise malformed_parameters({**_problems(error), **problems}) from None
        if problems:
            raise malformed_parameters(problems)
        return parameters

    def pinned(self) -> dict[str, str]:
        """The query parameters that a link to more of the same answer, such as the next page of a
        list, states beside the request's own, so that it reads what the request read."""
        return {}


FORMAT_PARAMETER = "format"
"""The query parameter that names the format of an answer (see `combupy.web.formats`), which no
parameters model declares."""


def given_more_than_once(values: Sequence[str]) -> str:
    """The problem of a parameter that takes one value, given the `values`."""
    return f"{listed([repr(value) for value in values])} are given, and it takes one value"


class Undeclared:
    """The marker of the field of a parameters model that holds the query parameters the model
    doesn't declare, by name, such as the series list's dimension filters:
    `Annotated[dict[str, str], Undeclared()]`. A model without one ignores them. `format`, which
    chooses an answer's format, is never one of them."""

    @staticmethod
    def holds(name: str, declared: Collection[str]) -> bool:
        """Whether the field holds the query parameter `name`, beside those `declared`."""
        return name not in declared and name != FORMAT_PARAMETER


def read_with[T](read: Callable[[str], T]) -> BeforeValidator:
    """The validator of a parameter whose text `read` turns into a value, raising ValueError
    with the problem when it can't. A value that isn't text, such as a default, is kept."""

    def validate(value: object) -> object:
        if not isinstance(value, str):
            return value
        try:
            return read(value)
        except ValueError as error:
            raise parameter_error(str(error)) from None

    return BeforeValidator(validate)


class NumericId:
    """The marker of a parameter that gives a numeric id, a whole number, such as an entity's:
    `Annotated[int, NumericId("entity")]`, or `Annotated[int | None, NumericId("entity")] = None`
    for an optional one. The OpenAPI document describes it as an integer."""

    def __init__(self, noun: str) -> None:
        self.noun = noun
        """What the id is of, such as `entity`, which the parameter's problem names."""

    def read(self, text: str) -> int:
        """The id `text` writes. Raises ValueError, naming the noun, when it writes none."""
        if not text.isascii() or not text.isdigit():
            article = "an" if self.noun[0] in "aeiou" else "a"
            raise ValueError(f"{text!r} is not {article} {self.noun} id, which is a whole number")
        return int(text)

    def __get_pydantic_core_schema__(
        self, source: Any, handler: GetCoreSchemaHandler
    ) -> core_schema.CoreSchema:
        return read_with(self.read).__get_pydantic_core_schema__(source, handler)

    def __get_pydantic_json_schema__(
        self, schema: core_schema.CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        return {"type": "integer"}


def parameter_error(text: str) -> PydanticCustomError:
    """The validation error of a parameter whose problem is `text`."""
    return PydanticCustomError("parameter", "{problem}", {"problem": text})


MISSING = "no value is given, and the route needs one"
"""The problem of a parameter that the route needs and the request leaves out."""


def malformed(error: ValidationError) -> ProblemError:
    """The 400 problem of the parameters that failed to read, or that the request leaves out:
    one item for each parameter."""
    return malformed_parameters(_problems(error))


def _problems(error: ValidationError) -> dict[str, str]:
    """What is wrong with each parameter that failed to read, or that the request leaves out,
    by name."""
    problems: dict[str, str] = {}
    for failure in error.errors(include_url=False):
        name = ".".join(str(part) for part in failure["loc"])
        problems.setdefault(name, MISSING if failure["type"] == "missing" else failure["msg"])
    return problems


def malformed_parameter(name: str, text: str) -> ProblemError:
    """The 400 problem of the parameter `name`, which reads, but which the view finds malformed
    once it knows more, such as a cursor from another list: `text` says what is wrong."""
    return malformed_parameters({name: text})


def malformed_parameters(problems: Mapping[str, str]) -> ProblemError:
    """The 400 problem of the parameters that `problems` names, each with what is wrong with it,
    `MISSING` for one the request leaves out: one item for each parameter."""
    missing = [name for name, text in problems.items() if text == MISSING]
    malformed = [name for name in problems if name not in missing]
    detail = ", and ".join(
        f"the parameter {names[0]} is {state}"
        if len(names) == 1
        else f"the parameters {listed(names)} are {state}"
        for names, state in ((missing, "missing"), (malformed, "malformed"))
        if names
    )
    items = [
        ProblemItem(detail=f"{name}: {text}", parameter=name) for name, text in problems.items()
    ]
    return ProblemError(400, detail, items)


class TimeZoneParameters(Parameters):
    """The `tz` parameter: the time zone of the response's timestamps."""

    tz: Annotated[str | None, read_with(conf.time_zone)] = None
    """A time zone of the IANA database, such as `America/Santiago`. The response's timestamps
    are ISO 8601 timestamps with its offset, and it reads plain dates and timestamps without an
    offset in the request. Default: the project's TIME_ZONE."""

    @property
    def time_zone(self) -> str:
        """The time zone of the response's timestamps: `tz`, or TIME_ZONE."""
        return self.tz or current().settings.TIME_ZONE


class AsOfParameters(TimeZoneParameters):
    """The parameters of a registry read: its as-of instant, `as_of`, and `tz`."""

    as_of: Annotated[datetime, WithJsonSchema({"type": "string"})] = Field(
        default_factory=lambda: datetime.now(UTC), validate_default=True
    )
    """The as-of instant: the instant the read looks at. An ISO 8601 timestamp, such as
    `2020-07-01T12:00:00-04:00` (a timestamp without an offset is local time in `tz`), or a plain
    date, such as `2020-07-01`, which means the start of that local day in `tz`. Default: now. In
    a URL, write a `+` in an offset as `%2B`."""

    @field_validator("as_of", mode="before")
    @classmethod
    def _read_as_of(cls, value: Any, info: ValidationInfo) -> Any:
        if not isinstance(value, str):
            return value
        zone = info.data.get("tz") or current().settings.TIME_ZONE
        try:
            return instant(value, zone)
        except PeriodError as error:
            raise parameter_error(_unreadable(value, error)) from None

    @field_validator("as_of")
    @classmethod
    def _in_time_zone(cls, value: datetime, info: ValidationInfo) -> datetime:
        """The as-of instant in the request's time zone, so that a problem that writes it, such
        as an entity that didn't exist then, writes it as the answers' instants are. An instant
        of year 1 that the time zone would write in year 0 stays in UTC."""
        try:
            return value.astimezone(ZoneInfo(info.data.get("tz") or current().settings.TIME_ZONE))
        except OverflowError:
            return value

    def pinned(self) -> dict[str, str]:
        """`as_of`, when the request left it out: the next page of a list reads the instant its
        first page read, not a later now."""
        pinned = super().pinned()
        if "as_of" not in self.model_fields_set:
            pinned["as_of"] = self.as_of.isoformat()
        return pinned


def _unreadable(value: str, error: PeriodError) -> str:
    """The problem of a parameter whose text `value` isn't an instant, as `error` says, with a
    hint when a `+` seems to have turned into a space."""
    text = str(error)
    if " " in value:
        text += " (a + in a query string reads as a space: write it as %2B)"
    return text


def _readable_instant(value: str | None, info: ValidationInfo) -> str | None:
    """`value`, if it is a date or an ISO timestamp that the request's time zone places, which
    the read then reads in that time zone. Raises a parameter's problem otherwise."""
    if value is not None:
        try:
            instant(value, info.data.get("tz") or current().settings.TIME_ZONE)
        except PeriodError as error:
            raise parameter_error(_unreadable(value, error)) from None
    return value


def _true_or_false(value: str) -> bool:
    """`true` or `false`, as a boolean. Raises ValueError for any other text."""
    if value not in ("true", "false"):
        raise ValueError(f"{value!r} is not true or false")
    return value == "true"


class RangeParameters(TimeZoneParameters):
    """The parameters of a read of points: its `ref_ts` range, `from` (included) and `until`
    (excluded unless `until_inclusive`), and `tz`, the time zone in which the range reads plain
    dates and timestamps without an offset, and of the answer's timestamps.

    `from` and `until` are kept as their text, which the query model reads in its time zone, as
    a query built in Python does."""

    from_: str | None = Field(default=None, alias="from")
    """The first `ref_ts` to read (included): an ISO 8601 timestamp, such as
    `2026-01-01T12:00:00-03:00` (a timestamp without an offset is local time in `tz`), or a plain
    date, such as `2026-01-01`, which means the start of that local day in `tz`. Default: no lower
    bound. In a URL, write a `+` in an offset as `%2B`."""
    until: str | None = None
    """The `ref_ts` to read until (excluded, unless `until_inclusive` is true), written as `from`
    is. Default: no upper bound."""
    until_inclusive: Annotated[bool, read_with(_true_or_false)] = False
    """Whether `until` itself is read: `true` or `false`."""

    _readable_range = field_validator("from_", "until")(_readable_instant)


ISSUE_PARAMETERS = ("issue", "known_at", "issued_at")
"""The parameters that state an issue mode, of which a read takes one at most."""


def _issue_word(value: str) -> str:
    """`known_at` or `all`, the issue modes a word states. Raises ValueError for any other
    text."""
    if value not in ISSUE_WORDS:
        raise ValueError(f"{value!r} is not {listed(ISSUE_WORDS, 'or')}")
    return value


class IssueParameters(Parameters):
    """The parameters of a read of a double-axis ticker's points that state its issue mode, how
    it reads the points' issues: `issue`, `known_at` or `issued_at`, at most one of them. A read
    that states none reads the points known at now. A read of a single-axis ticker states
    none."""

    issue: Annotated[Literal["known_at", "all"] | None, read_with(_issue_word)] = None
    """`all` reads every point, with `issue_ts` as a column; `known_at` reads, for each `ref_ts`,
    the point with the latest `issue_ts` at or before now, as a read that states no issue mode
    does."""
    known_at: str | None = None
    """Read, for each `ref_ts`, the point with the latest `issue_ts` at or before this instant:
    an ISO 8601 timestamp, or a plain date, read in `tz` as `from` is."""
    issued_at: str | None = None
    """Read only the points issued at this `issue_ts`, such as one run of a forecast: an ISO 8601
    timestamp, or a plain date, read in `tz` as `from` is."""

    _readable_issue = field_validator("known_at", "issued_at")(_readable_instant)

    @field_validator("known_at", "issued_at")
    @classmethod
    def _one_issue_mode(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is not None and info.field_name is not None:
            earlier = ISSUE_PARAMETERS[: ISSUE_PARAMETERS.index(info.field_name)]
            stated = [name for name in earlier if info.data.get(name) is not None]
            if stated:
                verb = "states" if len(stated) == 1 else "state"
                raise parameter_error(
                    f"a read takes one issue mode, and {listed(stated)} {verb} one already"
                )
        return value
