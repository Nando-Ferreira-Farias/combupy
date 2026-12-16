"""The Python builder of queries: `query(ticker)`, then a method per part of the query::

    from combupy.timeseries import query

    rows = (
        query("FPOWERGEN", time_zone="America/Santiago")
        .range("2026-01-01", "2026-02-01")
        .filter(power_plant=site, fuel=["diesel", "fuel_oil"], scenario="avg")
        .rows()
    )
    liquid_fuels = (
        query("FPOWERGEN")
        .filter(power_plant=site)
        .reduce("sum", "fuel", include=["diesel", "fuel_oil"])
        .pivot("scenario")
        .read()                 # wide: a column per scenario, and `columns`
    )
    daily_liquid_fuels = (
        query("FPOWERGEN")
        .filter(power_plant=site, scenario="avg")
        .reduce("sum", "fuel", include=["diesel", "fuel_oil"])
        .resample("1 day", "sum")   # local days: 23 or 25 hours across DST
        .rows()
    )

`query_series(id)` starts a query of one series, by its id: its ticker's, with each dimension
filtered to the series' value.

Each method returns a new builder, and checks the query it builds at once, so that a mistake
raises `pydantic.ValidationError` where it is made. `model` is the query as the query model holds
it: equal to the same query parsed from JSON. The builder turns Python values into the model's
JSON values: an entity into its id, a date or a datetime into an ISO string.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

from combupy.models import EntityType, Hierarchy
from combupy.periods import InstantLike
from combupy.timeseries.query_model import KNOWN_AT_NOW, Aggregation, Query
from combupy.timeseries.reads import QueryResult, read_points
from combupy.timeseries.store import transaction


def query(ticker: str, *, time_zone: str | None = None) -> QueryBuilder:
    """Start a query of the ticker `ticker`. `time_zone` is the IANA time zone of plain dates and
    naive timestamps in the query, and of the result's timestamps (default: TIME_ZONE)."""
    document: dict[str, Any] = {"ticker": ticker}
    if time_zone is not None:
        document["time_zone"] = time_zone
    return QueryBuilder(Query.model_validate(document))


def query_series(series_id: int, *, time_zone: str | None = None) -> QueryBuilder:
    """Start a query of one series, by its id: a query of its ticker that filters each dimension
    to the series' value. `time_zone` is as `query`'s. Raises `LookupError` if there is no series
    `series_id`.

    The query reads the series' points: give it a range, and on a double-axis ticker an issue
    mode."""
    with transaction() as store:
        series = store.get_series(series_id)
    return query(series.ticker, time_zone=time_zone).filter(**series.dimensions)


class QueryBuilder:
    """A query being built. Its methods return new builders, and leave this one as it is."""

    def __init__(self, model: Query) -> None:
        self.model = model
        """The query as the query model holds it."""

    def range(
        self,
        from_: InstantLike | None = None,
        until: InstantLike | None = None,
        *,
        until_inclusive: bool = False,
    ) -> QueryBuilder:
        """Read the `ref_ts` from `from_` (included) until `until` (excluded, unless
        `until_inclusive`). None leaves that side open. Plain dates and naive timestamps are
        local to the query's time zone."""
        return self._with(
            {"from": _instant(from_), "until": _instant(until), "until_inclusive": until_inclusive}
        )

    def known_at(self, instant: InstantLike | None = None) -> QueryBuilder:
        """Read a double-axis ticker as known at `instant`: for each series and `ref_ts`, the
        point with the latest `issue_ts` at or before it. Without `instant`, the query reads
        known at now (`"known_at"`), as it does when it states no issue mode. It replaces the
        issue mode the query had."""
        issue = KNOWN_AT_NOW if instant is None else {"known_at": _instant(instant)}
        return self._with({"issue": issue})

    def issued_at(self, instant: InstantLike) -> QueryBuilder:
        """Read only the points of a double-axis ticker issued at `instant`, such as one run of a
        forecast. It replaces the issue mode the query had."""
        return self._with({"issue": {"at": _instant(instant)}})

    def all_issues(self) -> QueryBuilder:
        """Read every issue of a double-axis ticker's points, with `issue_ts` as a column. It
        replaces the issue mode the query had."""
        return self._with({"issue": "all"})

    def filter(self, **values: Any) -> QueryBuilder:
        """Filter each named dimension to a value, or to any of a list of values. An entity
        dimension's value may be an entity, an id or a key. A dimension's operation replaces
        the one it had."""
        filters = {name: {"filter": _filter_value(value)} for name, value in values.items()}
        return self._with_operations(filters)

    def keep(self, *names: str, include: Any = None, exclude: Any = None) -> QueryBuilder:
        """Keep each named dimension: each of its values stays as its own rows. `include` keeps
        only the values it gives, and `exclude` all but those: a value, or a list of them. A
        dimension's operation replaces the one it had."""
        keep = {"keep": _values(include, exclude)}
        return self._with_operations(dict.fromkeys(names, keep))

    def reduce(
        self, aggregation: Aggregation, *names: str, include: Any = None, exclude: Any = None
    ) -> QueryBuilder:
        """Reduce each named dimension with `aggregation` (sum, mean, min, max or count): points
        that differ only by its value become one. `include` aggregates only the values it gives,
        and `exclude` all but those: a value, or a list of them. A dimension's operation
        replaces the one it had."""
        reduce = {"reduce": aggregation, **_values(include, exclude)}
        return self._with_operations(dict.fromkeys(names, reduce))

    def pivot(self, *names: str, include: Any = None, exclude: Any = None) -> QueryBuilder:
        """Pivot each named dimension: each of its values becomes a column. `include` pivots
        only the values it gives, and `exclude` all but those: a value, or a list of them. A
        dimension's operation replaces the one it had."""
        pivot = {"pivot": _values(include, exclude)}
        return self._with_operations(dict.fromkeys(names, pivot))

    def under(
        self,
        name: str,
        entity: EntityType | int | str,
        hierarchy: type[Hierarchy] | str,
        *,
        as_of: InstantLike | None = None,
    ) -> QueryBuilder:
        """Apply the operation of the entity dimension `name` only to the entities below
        `entity` (an entity, an id or a key) in `hierarchy` (a class or a code), in its tree at
        `as_of` (default: now). `entity` itself is not one of them.

        The dimension needs its operation first, and keeps this selector when the operation
        changes. Raises `ValueError` if it has none yet."""
        dimensions = self.model.model_dump()["dimensions"]
        if name not in dimensions:
            raise ValueError(
                f"the dimension {name} has no operation yet: state it, then the entities it"
                " applies to"
            )
        dimensions[name]["under"] = {
            "entity": _dimension_value(entity),
            "hierarchy": hierarchy if isinstance(hierarchy, str) else str(hierarchy._meta.code),
            "as_of": _instant(as_of),
        }
        return self._with({"dimensions": dimensions})

    def resample(self, every: str, aggregation: Aggregation) -> QueryBuilder:
        """Resample the points into buckets of `ref_ts`, each `every` long (such as `1 day`),
        aggregated with `aggregation` (sum, mean, min, max or count). This replaces the
        resampling the query had."""
        return self._with({"resample": {"every": every, "agg": aggregation}})

    def rows(self) -> list[dict[str, Any]]:
        """Read the query, and return its rows: see `QueryResult.rows`."""
        return self.read().rows()

    def read(self) -> QueryResult:
        """Read the query: see `combupy.timeseries.read_points`."""
        return read_points(self.model)

    def _with(self, changes: Mapping[str, Any]) -> QueryBuilder:
        """The query with the fields `changes` gives, as the query model reads them."""
        document = self.model.model_dump(exclude_unset=True) | dict(changes)
        return QueryBuilder(Query.model_validate(document))

    def _with_operations(self, operations: Mapping[str, dict[str, Any]]) -> QueryBuilder:
        """The query with `operations`, in their object forms by dimension name, as the query
        model reads them. Each dimension keeps the `under` selector it had."""
        dimensions = self.model.model_dump()["dimensions"]
        for name, operation in operations.items():
            dimensions[name] = operation | {"under": dimensions.get(name, {}).get("under")}
        return self._with({"dimensions": dimensions})


def _instant(value: InstantLike | None) -> str | None:
    """`value` as the query model writes an instant."""
    if isinstance(value, datetime | date):
        return value.isoformat()
    return value


def _filter_value(value: Any) -> Any:
    """`value` as the query model writes a filter's values: entities as their ids."""
    if isinstance(value, list | tuple):
        return [_dimension_value(item) for item in value]
    return _dimension_value(value)


def _values(include: Any, exclude: Any) -> dict[str, Any]:
    """`include` and `exclude` as the query model writes an operation's values."""
    values = {"include": include, "exclude": exclude}
    return {key: _filter_value(value) for key, value in values.items() if value is not None}


def _dimension_value(value: Any) -> Any:
    return value.id if isinstance(value, EntityType) else value
