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
- `time_zone`, for plain dates and naive timestamps in the query, and for the result's `ref_ts`
  and `issue_ts` (default: TIME_ZONE);
- one operation for each of the ticker's dimensions (ADR-0006), in `dimensions`;
- on a double-axis ticker, `issue`, the issue mode: `{"known_at": <instant>}` reads, for each
  series and `ref_ts`, the point with the latest `issue_ts` at or before the instant, and
  `"known_at"` the same at now, by the database's clock, as a query that leaves `issue` out does;
  `{"at": <instant>}` reads one `issue_ts`; `"all"` reads every issue, with `issue_ts` as a
  column. A query of a single-axis ticker states no issue mode at all;
- optionally, `resample`: buckets of `ref_ts` that the points are aggregated into, after the
  dimension operations and before pivot (`{"every": "1 day", "agg": "sum"}`).

Each operation has an object form, named by its key:

- `{"filter": [...]}` keeps only the given values, and the dimension as a column;
- `{"keep": {}}` keeps each value as its own rows;
- `{"reduce": "sum"}` aggregates the dimension away (`AGGREGATIONS`);
- `{"pivot": {}}` turns each value into a column, in the wide format.

Keep, reduce and pivot apply to all the dimension's values, or only to those an `include` lists,
or to all but those an `exclude` lists (`{"keep": {"exclude": [...]}}`, `{"reduce": "sum",
"include": [...]}`). Shorter forms: the words `keep` and `pivot` stand for the operation over
all values, and any other value, or a list of values, is a filter (so a filter by the value
`keep` is written `["keep"]`). `_operation` turns short forms into object forms before
validation, so the model always holds the object form, and a query reads back the same however
it was written.

An entity dimension's operation may also carry `under`, which selects the entities below an
entity in a hierarchy at an as-of instant before the operation applies:
`{"reduce": "sum", "under": {"entity": "cl.region.nuble", "hierarchy": "geo_admin"}}`.

The model's JSON Schema (`Query.model_json_schema()`) describes every object, field and type in
the docstrings' words (`use_attribute_docstrings`, and a `Field` description on each type alias),
for the HTTP API's OpenAPI document. Parsing checks the query on its own, and raises
`pydantic.ValidationError`. `Query.problems`
checks it against the ticker's definition: every dimension stated, none unknown, each operation
fit for its dimension, no issue mode on a single-axis ticker, and resampling only of numbers.
Reading a query raises `QueryError` with those problems.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from typing import TYPE_CHECKING, Annotated, Any, Literal, Self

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
    model_validator,
)
from pydantic_core import PydanticCustomError

from combupy.conf import time_zone as known_time_zone
from combupy.periods import PeriodError, instant, length_parts, length_pattern
from combupy.schema.tables import BIGINT
from combupy.text import listed
from combupy.timeseries.definitions import (
    Dimension,
    EntityDimension,
    RefusedError,
    Ticker,
    ValueType,
    dimensions_named,
)

if TYPE_CHECKING:
    from combupy.catalog import Catalog


def _dimension_value(value: Any) -> Any:
    if isinstance(value, bool) or not isinstance(value, int | str):
        raise PydanticCustomError(
            "dimension_value",
            "a dimension's value is text, or an entity's id or key, not {value}",
            {"value": repr(value)},
        )
    if isinstance(value, int) and value not in BIGINT:
        raise PydanticCustomError(
            "entity_id",
            "an entity's id is a 64-bit integer, and {value} is beyond its range",
            {"value": value},
        )
    return value


type DimensionValue = Annotated[
    StrictInt | StrictStr,
    BeforeValidator(_dimension_value),
    Field(
        description="A dimension's value: text for a value dimension; for an entity dimension,"
        " an entity's id (an integer) or its key (a string)."
    ),
]
"""A dimension's value in a query: text for a value dimension; for an entity dimension, an
entity's id (an integer) or its key (a string)."""

type DimensionValueList = Annotated[
    list[DimensionValue],
    Field(min_length=1, description="A list of at least one dimension value."),
]
"""A list of at least one dimension value."""


def _listed(value: Any) -> Any:
    """`value`, a list of dimension values or one, as a list."""
    return value if isinstance(value, list | tuple) else [value]


def _readable_instant(value: str) -> str:
    try:
        instant(value, "UTC")
    except PeriodError as error:
        raise PydanticCustomError("instant", str(error)) from None
    return value


type Instant = Annotated[
    StrictStr,
    AfterValidator(_readable_instant),
    Field(
        description="An instant: an ISO 8601 timestamp, such as `2026-01-01T12:00:00-03:00`, or a"
        " plain date, such as `2026-01-01`. A plain date is the start of that local day, and a"
        " timestamp without an offset local time, in the query's time zone."
    ),
]
"""An instant in a query: an ISO timestamp, or a plain date. Plain dates and naive timestamps are
read in the query's time zone."""


def dimension_problems(ticker: Ticker, named: Collection[str]) -> list[str]:
    """What makes a query that gives an operation to each dimension `named` unfit for `ticker`:
    the dimensions it leaves out, and those the ticker lacks. It needs only the names, so that
    a query the query model can't read is checked too, as the HTTP API's values route does."""
    found = []
    names = [dimension.name for dimension in ticker.dimensions]
    if missing := [name for name in names if name not in named]:
        verb = "has" if len(missing) == 1 else "have"
        found.append(
            f"every dimension needs an operation, and the {dimensions_named(missing)} {verb} none"
        )
    if unknown := [name for name in named if name not in names]:
        found.append(f"{ticker.code} has no {dimensions_named(unknown)}")
    return found


class QueryError(RefusedError):
    """A query is refused for the ticker it reads. `problems` lists every reason."""

    refused = "the query of {ticker} is"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, use_attribute_docstrings=True)


class Under(_Strict):
    """The under selector of an entity dimension: the entities below `entity` in the tree of
    `hierarchy` at `as_of`, to which the dimension's operation then applies. `entity` itself is
    not one of them.

    The tree is the one the hierarchy's reads give at that instant, with each child's edge from
    the dataset that ranks first. An entity that nothing places in the hierarchy then has
    nothing under it."""

    entity: DimensionValue
    """The entity whose descendants are selected: its id, or its key."""
    hierarchy: StrictStr = Field(min_length=1)
    """The code of the hierarchy."""
    as_of: Instant | None = None
    """The instant whose tree is read, or None for now."""


class Filter(_Strict):
    """The filter operation: only the series whose value of the dimension is one of `filter`.
    The dimension stays as a column."""

    filter: tuple[DimensionValue, ...]
    """The values to keep: one value, or a list of them."""
    under: Under | None = None
    """The entities the operation applies to, on an entity dimension, or None for all."""

    @field_validator(
        "filter", mode="before", json_schema_input_type=DimensionValue | DimensionValueList
    )
    @classmethod
    def _one_or_more(cls, value: Any) -> Any:
        return _listed(value)

    @field_validator("filter")
    @classmethod
    def _not_empty(cls, value: tuple[DimensionValue, ...]) -> tuple[DimensionValue, ...]:
        if not value:
            raise PydanticCustomError("filter_empty", "a filter needs at least one value")
        return value

    def problems(self, dimension: Dimension, ticker: Ticker) -> list[str]:
        """What makes the operation unfit for `dimension` of `ticker`, if anything."""
        return [
            *_not_text(dimension, self.filter, "be filtered by"),
            *_not_selectable(dimension, self.under),
        ]


class Values(_Strict):
    """Which of a dimension's values an operation applies to: all of them, only those `include`
    lists, or all but those `exclude` lists."""

    include: tuple[DimensionValue, ...] | None = None
    """The only values to apply the operation to: one value, or a list of them."""
    exclude: tuple[DimensionValue, ...] | None = None
    """The values not to apply the operation to: one value, or a list of them."""

    @field_validator(
        "include",
        mode="before",
        json_schema_input_type=DimensionValue | DimensionValueList | None,
    )
    @classmethod
    def _one_or_some(cls, value: Any) -> Any:
        return value if value is None else _listed(value)

    @field_validator(
        "exclude",
        mode="before",
        json_schema_input_type=DimensionValue | list[DimensionValue] | None,
    )
    @classmethod
    def _one_or_more(cls, value: Any) -> Any:
        return value if value is None else _listed(value)

    @field_validator("include")
    @classmethod
    def _include_some(
        cls, value: tuple[DimensionValue, ...] | None
    ) -> tuple[DimensionValue, ...] | None:
        if value == ():
            raise PydanticCustomError("include_empty", "an include needs at least one value")
        return value

    @model_validator(mode="after")
    def _include_or_exclude(self) -> Self:
        if self.include is not None and self.exclude is not None:
            raise PydanticCustomError(
                "include_and_exclude", "values are either included or excluded, not both"
            )
        return self

    def value_problems(self, dimension: Dimension) -> list[str]:
        """What makes the values unfit for `dimension`, if anything."""
        return [
            *_not_text(dimension, self.include or (), "include"),
            *_not_text(dimension, self.exclude or (), "exclude"),
        ]


class Keep(_Strict):
    """The keep operation: each of the dimension's values stays as its own rows."""

    keep: Values
    """The values to keep: all of them, unless it includes or excludes some."""
    under: Under | None = None
    """The entities the operation applies to, on an entity dimension, or None for all."""

    def problems(self, dimension: Dimension, ticker: Ticker) -> list[str]:
        """What makes the operation unfit for `dimension` of `ticker`, if anything."""
        return [*self.keep.value_problems(dimension), *_not_selectable(dimension, self.under)]


type Aggregation = Annotated[
    Literal["sum", "mean", "min", "max", "count"],
    Field(
        description="How points' values are aggregated: their `sum`, `mean`, `min`, `max` or"
        " `count`. Each ignores null values, and gives null for only null ones."
    ),
]

AGGREGATIONS: tuple[Aggregation, ...] = ("sum", "mean", "min", "max", "count")
"""How points may be aggregated. Each ignores NULL values, and gives NULL for only NULL ones."""

NUMERIC_VALUE_TYPES: tuple[ValueType, ...] = ("float", "int", "numeric")
"""The value types whose points may be aggregated."""


class Reduce(Values):
    """The reduce operation: the dimension is aggregated away. Points that differ only by the
    dimension's value become one point, whose value aggregates theirs with `reduce`.

    `include` and `exclude` say which of the dimension's values are aggregated, as `Values`
    does. Dimensions reduced with one aggregation are reduced in one step, over all their points;
    with different ones, one at a time, in the ticker's dimension order."""

    reduce: Aggregation
    """How the points' values are aggregated."""
    under: Under | None = None
    """The entities the operation applies to, on an entity dimension, or None for all."""

    def problems(self, dimension: Dimension, ticker: Ticker) -> list[str]:
        """What makes the operation unfit for `dimension` of `ticker`, if anything."""
        found = [*self.value_problems(dimension), *_not_selectable(dimension, self.under)]
        if ticker.value_type not in NUMERIC_VALUE_TYPES:
            found.append(
                f"the dimension {dimension.name} can't be reduced, since {ticker.code} holds"
                f" {ticker.value_type} values, not numbers"
            )
        return found


class Pivot(_Strict):
    """The pivot operation: each of the dimension's values becomes a column of the result, which
    is then in the wide format."""

    pivot: Values
    """The values that become columns: all of them, unless it includes or excludes some."""
    under: Under | None = None
    """The entities the operation applies to, on an entity dimension, or None for all."""

    def problems(self, dimension: Dimension, ticker: Ticker) -> list[str]:
        """What makes the operation unfit for `dimension` of `ticker`, if anything."""
        return [*self.pivot.value_problems(dimension), *_not_selectable(dimension, self.under)]


type Operation = Annotated[
    Filter | Keep | Reduce | Pivot,
    Field(
        description="A dimension operation, in its object form, named by its key: `filter`,"
        " `keep`, `reduce` or `pivot`."
    ),
]
"""A dimension operation, in its object form."""

type WrittenOperation = Annotated[
    DimensionValue | DimensionValueList | Literal["keep", "pivot"] | Operation,
    Field(
        description="A dimension operation, as a query may write it: its object form, or a"
        " shorter one. Short forms: a value or a list of values is a filter by them, and the word"
        " `keep` or `pivot` is that operation over every value of the dimension. The words are"
        ' reserved: a filter by the value `keep` is written `["keep"]`.'
    ),
]
"""A dimension operation as a query may write it: a value or a list of values to filter by, the
word `keep` or `pivot` for the operation over every value, or an operation's object."""

OPERATION_FORMS: dict[str, type[Operation]] = {
    "filter": Filter,
    "keep": Keep,
    "reduce": Reduce,
    "pivot": Pivot,
}
"""The operations, by the key that names each in its object form."""

OPERATIONS: tuple[str, ...] = tuple(OPERATION_FORMS)
"""The keys that name an operation in its object form."""

WORDS: dict[str, dict[str, Any]] = {"keep": {"keep": {}}, "pivot": {"pivot": {}}}
"""The operations that a word stands for, as their object forms. The words are reserved: a
filter by such a value is written as a list, `["keep"]`, or as an object."""


def _operation(value: Any) -> Any:
    """An operation, from its object form or a shorter one.

    Each operation is validated as the class its key names, so that a mistake gives one error,
    located in that operation's object."""
    if isinstance(value, BaseModel):
        return value
    if isinstance(value, str) and value in WORDS:
        value = WORDS[value]
    if isinstance(value, dict):
        keys = [key for key in OPERATIONS if key in value]
        if len(keys) != 1:
            raise PydanticCustomError(
                "operation",
                "an operation's object names exactly one of {operations}",
                {"operations": listed(OPERATIONS, "or")},
            )
        return OPERATION_FORMS[keys[0]].model_validate(value)
    if isinstance(value, str | int | list) and not isinstance(value, bool):
        return Filter.model_validate({"filter": value})
    raise PydanticCustomError(
        "operation",
        "an operation is a value or a list of values to filter by, one of the words {words},"
        " or an object that names one of {operations}",
        {"words": listed(list(WORDS), "or"), "operations": listed(OPERATIONS, "or")},
    )


class KnownAt(_Strict):
    """The known-at issue mode at an instant: for each series and `ref_ts`, the point with the
    latest `issue_ts` at or before `known_at`. `KNOWN_AT_NOW` is the same at now, as a query of a
    double-axis ticker without an issue mode reads it."""

    known_at: Instant
    """The instant the points were known at."""


class IssuedAt(_Strict):
    """The at issue mode: only the points issued at `at`, one run of a forecast."""

    at: Instant
    """The `issue_ts` of the points to read."""


ALL_ISSUES = "all"
"""The all issue mode: every point, with `issue_ts` as a column."""

KNOWN_AT_NOW = "known_at"
"""The known-at issue mode at now, by the database's clock: what a query of a double-axis ticker
that states no issue mode reads."""

ISSUE_WORDS = (KNOWN_AT_NOW, ALL_ISSUES)
"""The issue modes that a word stands for."""

ISSUE_MODES = ("known_at", "at")
"""The keys that name an issue mode in its object form."""


def _issue_mode(value: Any) -> str | None:
    """Which issue mode `value` is, or None if it is none of them."""
    if isinstance(value, KnownAt):
        return "known_at"
    if isinstance(value, IssuedAt):
        return "at"
    if isinstance(value, str) and value in ISSUE_WORDS:
        return f"word {value}"
    if isinstance(value, dict):
        named = [key for key in ISSUE_MODES if key in value]
        return named[0] if len(named) == 1 else None
    return None


type IssueMode = Annotated[
    Annotated[KnownAt, Tag("known_at")]
    | Annotated[IssuedAt, Tag("at")]
    | Annotated[Literal["known_at"], Tag(f"word {KNOWN_AT_NOW}")]
    | Annotated[Literal["all"], Tag(f"word {ALL_ISSUES}")],
    Discriminator(
        _issue_mode,
        custom_error_type="issue_mode",
        custom_error_message=(
            'an issue mode is "known_at" or "all", or an object that names one of known_at or at'
        ),
    ),
    Field(
        description='How a query reads a double-axis ticker\'s issues: `{"known_at": <instant>}`'
        " reads, for each series and `ref_ts`, the point with the latest `issue_ts` at or before"
        ' the instant, and `"known_at"` the same at now; `{"at": <instant>}` reads the points'
        ' issued at one `issue_ts`; `"all"` reads every point, with `issue_ts` as a column.'
    ),
]
"""How a query reads a double-axis ticker's issues: `{"known_at": <instant>}`, `"known_at"`
(known at now), `{"at": <instant>}` or `"all"`."""


_EVERY_UNITS = ("minute", "hour", "day", "week", "month", "year")
_CALENDAR_UNITS = {"month", "year"}
"""The units of a bucket's length that `time_bucket` can't mix with the others."""


class Resample(_Strict):
    """Resampling: the points in buckets of `ref_ts`, each `every` long. Points that differ
    only by their `ref_ts` within a bucket become one point, at the bucket's start, whose value
    aggregates theirs with `agg`.

    Buckets follow the local calendar of the query's time zone: a day's bucket starts at local
    midnight and lasts 23 or 25 hours across a DST change."""

    every: StrictStr = Field(json_schema_extra={"pattern": f"^{length_pattern(_EVERY_UNITS)}$"})
    """How long each bucket is: a number of minutes, hours, days, weeks, months or years, such
    as `1 day`, `15 minutes` or `1 hour 30 minutes`. Months and years don't mix with the other
    units. Weeks start on Mondays."""
    agg: Aggregation
    """How the points' values in a bucket are aggregated."""

    @field_validator("every")
    @classmethod
    def _length_of_time(cls, value: str) -> str:
        parts = length_parts(value, _EVERY_UNITS)
        if not parts:
            raise PydanticCustomError(
                "every",
                "{every} is not a length of time in minutes, hours, days, weeks, months or years,"
                " such as 1 day",
                {"every": repr(value)},
            )
        if not any(number for number, _ in parts):
            raise PydanticCustomError(
                "every", "buckets need a length above 0, not {every}", {"every": repr(value)}
            )
        units = {unit for _, unit in parts}
        if units & _CALENDAR_UNITS and units - _CALENDAR_UNITS:
            raise PydanticCustomError(
                "every",
                "buckets of months or years can't add weeks, days, hours or minutes, as {every}"
                " does",
                {"every": repr(value)},
            )
        return value

    def problems(self, ticker: Ticker) -> list[str]:
        """What makes resampling unfit for `ticker`, if anything: as reduce does, it needs
        numbers."""
        if ticker.value_type not in NUMERIC_VALUE_TYPES:
            return [
                f"{ticker.code} can't be resampled, since it holds {ticker.value_type} values,"
                " not numbers"
            ]
        return []


class Query(_Strict):
    """A query of a ticker's points: the ticker, a `ref_ts` range, a time zone, and one
    operation for each of the ticker's dimensions."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
        use_attribute_docstrings=True,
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
    dimensions: dict[
        str,
        Annotated[Operation, BeforeValidator(_operation, json_schema_input_type=WrittenOperation)],
    ] = Field(default_factory=dict)
    """The operation of each dimension, by the dimension's name."""
    issue: IssueMode | None = None
    """How a double-axis ticker's issues are read, or None for known at now, as `"known_at"`
    reads them. A single-axis ticker takes none."""
    resample: Resample | None = None
    """The buckets of `ref_ts` the points are resampled into, after the dimension operations
    and before pivot, or None to keep each `ref_ts`."""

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

    def problems(self, ticker: Ticker, catalog: Catalog) -> list[str]:
        """What makes the query unfit for `ticker`'s definition, if anything, with the `under`
        selectors that name a hierarchy the entity `catalog` lacks. An entity an `under` selector
        names is only looked for in the database: see `read_points`."""
        found = dimension_problems(ticker, self.dimensions)
        for dimension in ticker.dimensions:
            if (operation := self.dimensions.get(dimension.name)) is not None:
                found.extend(operation.problems(dimension, ticker))
                found.extend(_unknown_hierarchy(dimension, operation.under, catalog))
        if self.issue is not None and ticker.time_axis_mode == "single":
            found.append(
                f"{ticker.code} is a single-axis ticker, so a query of it takes no issue mode"
            )
        if self.resample is not None:
            found.extend(self.resample.problems(ticker))
        return found

    def check(self, ticker: Ticker, catalog: Catalog) -> None:
        """Raise `QueryError` unless the query fits `ticker`'s definition and the entity
        `catalog`'s hierarchies (see `problems`)."""
        if found := self.problems(ticker, catalog):
            raise QueryError(self.ticker, found)


def _not_text(dimension: Dimension, values: Sequence[DimensionValue], verb: str) -> list[str]:
    """A problem if a value dimension is given values that aren't text: it can't `verb` them."""
    if isinstance(dimension, EntityDimension):
        return []
    numbers = [str(value) for value in values if not isinstance(value, str)]
    if numbers:
        return [
            f"the dimension {dimension.name} holds text, so it can't {verb} {listed(numbers, 'or')}"
        ]
    return []


def _not_selectable(dimension: Dimension, under: Under | None) -> list[str]:
    """A problem if a value dimension is given an `under` selector: only entities are under
    others."""
    if under is None or isinstance(dimension, EntityDimension):
        return []
    return [
        f"the dimension {dimension.name} holds text, so it can't select the entities under"
        f" {under.entity}"
    ]


def _unknown_hierarchy(dimension: Dimension, under: Under | None, catalog: Catalog) -> list[str]:
    """A problem if an entity dimension's `under` selector names a hierarchy that the entity
    `catalog` lacks."""
    if (
        under is None
        or not isinstance(dimension, EntityDimension)
        or under.hierarchy in catalog.hierarchies
    ):
        return []
    return [
        f"the dimension {dimension.name} can't select the entities in the hierarchy"
        f" {under.hierarchy}, since there is no such hierarchy"
    ]
