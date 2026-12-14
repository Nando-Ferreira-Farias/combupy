"""The ticker plan: what makes the time-series catalog match the ticker files, shown before it is
carried out, as a sync's plan is (`combupy apply`).

`plan_tickers` compares the tickers the files declare (`DesiredTickers`) with the catalog's, ticker
by ticker, in the order of their codes:

- a ticker only the files declare: a create;
- a ticker both hold: an update of the fields that differ, and an added dimension for each
  dimension the files append, with its default;
- a ticker only the catalog holds: a delete, with how many series and points go with it (none
  with `no_delete`).

A change that `update_ticker` refuses is a violation, and every one is reported: a frozen field
of a ticker with series, a dimension removed, renamed, reordered or changed, a dimension added to
a ticker with series without a default, a default that isn't an entity of the dimension's type, or
a data table that holds another kind of point.

`sync_with_tickers` syncs datasets and then carries out the ticker plan in the same transaction,
so that an entity dimension's default may name a key that one of the datasets claims, as `apply`
does. A violation in either changes nothing.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import sqlalchemy as sa

from combupy.facts import DesiredState
from combupy.registry import Registry, current
from combupy.state import ResolvedEntity
from combupy.sync import Plan, sync_all
from combupy.timeseries.catalog import TickerCatalog, TickerCounts
from combupy.timeseries.data_tables import PointKind
from combupy.timeseries.definitions import (
    FROZEN_FIELDS,
    Dimension,
    EntityDimension,
    Ticker,
    TickerError,
    dimension_changes,
    frozen_problems,
)
from combupy.timeseries.ticker_files import DesiredTickers

FIELDS = ("name", "description", "unit", "value_type", "time_axis_mode", "data_table")
"""The fields of a ticker that an update may change: its labels, and, until it has series, the
frozen ones but its code."""


@dataclass(frozen=True)
class CreateTicker:
    """A ticker to create."""

    ticker: Ticker
    op: Literal["create"] = "create"

    @property
    def code(self) -> str:
        return self.ticker.code


@dataclass(frozen=True)
class UpdateTicker:
    """A ticker's fields to change: `changes` holds each one's old and new value, by name."""

    code: str
    changes: Mapping[str, tuple[str, str]]
    op: Literal["update"] = "update"


@dataclass(frozen=True)
class AddDimension:
    """A dimension to append to a ticker, with the value every existing series takes (a key for an
    entity dimension), or None."""

    code: str
    dimension: Dimension
    default: str | None
    op: Literal["add_dimension"] = "add_dimension"


@dataclass(frozen=True)
class DeleteTicker:
    """A ticker to delete, with its series and their points (`counts` says how many)."""

    ticker: Ticker
    counts: TickerCounts
    op: Literal["delete"] = "delete"

    @property
    def code(self) -> str:
        return self.ticker.code


type TickerPlanEntry = CreateTicker | UpdateTicker | AddDimension | DeleteTicker


@dataclass(frozen=True)
class TickerViolation:
    """A change of the ticker `ticker` that the ticker plan can't make."""

    ticker: str
    message: str

    def __str__(self) -> str:
        return f"{self.ticker}: {self.message}"


class TickerViolationError(Exception):
    """The ticker plan makes changes it can't. `violations` lists every one."""

    def __init__(self, violations: Sequence[TickerViolation]) -> None:
        self.violations = list(violations)
        count = "a change" if len(violations) == 1 else f"{len(violations)} changes"
        super().__init__(
            f"the ticker plan makes {count} it can't:" + "".join(f"\n  {v}" for v in violations)
        )


@dataclass(frozen=True)
class TickerPlan:
    """What making the time-series catalog match the ticker files does, or would do."""

    entries: tuple[TickerPlanEntry, ...] = ()
    """By ticker code: each ticker's update before the dimensions added to it."""
    violations: tuple[TickerViolation, ...] = ()
    """The changes the plan can't make. A plan with violations changes nothing."""
    executed: bool = False
    """Whether the plan was carried out."""


def sync_with_tickers(
    desired: Sequence[DesiredState],
    tickers: DesiredTickers,
    *,
    dry_run: bool = False,
    no_delete: bool = False,
) -> tuple[list[Plan], TickerPlan]:
    """Sync the datasets' `desired` states as one write (`combupy.sync.sync_all`), then make the
    time-series catalog match `tickers`, in the same transaction, and return the datasets' plans
    and the ticker plan.

    An entity dimension's default may name a key that one of the datasets claims. With
    `no_delete`, the tickers that `tickers` leaves out stay, as do the versions the datasets leave
    out. Raises `RuleViolationError` if the datasets break a rule and `TickerViolationError` if
    the ticker plan has violations, changing nothing. With `dry_run`, changes nothing and returns
    the plans with their violations instead.
    """
    registry = current()
    planned: list[TickerPlan] = []

    def then(connection: sa.Connection, entities: Mapping[str, ResolvedEntity]) -> None:
        planned.append(
            _carry_out(
                TickerCatalog(connection, registry),
                tickers,
                entities,
                dry_run=dry_run,
                no_delete=no_delete,
            )
        )

    plans = sync_all(desired, dry_run=dry_run, no_delete=no_delete, then=then)
    return plans, planned[0]


def _carry_out(
    catalog: TickerCatalog,
    tickers: DesiredTickers,
    entities: Mapping[str, ResolvedEntity],
    *,
    dry_run: bool,
    no_delete: bool,
) -> TickerPlan:
    """Plan making `catalog` match `tickers`, and carry the plan out unless `dry_run`.

    Every ticker the plan may change is locked first, in the order of the codes, before anything
    is created."""
    if not dry_run:
        codes = {ticker.code for ticker in tickers.tickers}
        if not no_delete:
            codes |= {ticker.code for ticker in catalog.all()}
        for code in sorted(codes):
            catalog.lock(code)
    plan = plan_tickers(catalog, tickers, entities, no_delete=no_delete)
    if dry_run:
        return plan
    if plan.violations:
        raise TickerViolationError(plan.violations)
    try:
        for entry in plan.entries:
            match entry:
                case CreateTicker(ticker=ticker):
                    catalog.create(ticker)
                case UpdateTicker(code=code, changes=changes):
                    fields: dict[str, Any] = {name: new for name, (_, new) in changes.items()}
                    catalog.update(code, **fields)
                case AddDimension(code=code, dimension=dimension, default=default):
                    catalog.add_dimension(code, dimension, default=default)
                case DeleteTicker(ticker=ticker):
                    catalog.delete(ticker.code, cascade=True)
    except TickerError as error:
        raise TickerViolationError(
            [TickerViolation(error.code, problem) for problem in error.problems]
        ) from error
    return dataclasses.replace(plan, executed=True)


def plan_tickers(
    catalog: TickerCatalog,
    tickers: DesiredTickers,
    entities: Mapping[str, ResolvedEntity],
    *,
    no_delete: bool = False,
) -> TickerPlan:
    """The plan that makes `catalog` match `tickers`, checking the entity dimensions' defaults
    against `entities`, the registry's entities by key, as the write leaves them."""
    stored = {ticker.code: ticker for ticker in catalog.all()}
    desired = {ticker.code: ticker.normalized() for ticker in tickers.tickers}
    tables = _DataTables(catalog)
    entries: list[TickerPlanEntry] = []
    violations: list[TickerViolation] = []
    for code in sorted(stored.keys() | desired.keys()):
        if code not in stored:
            entries.append(CreateTicker(desired[code]))
            found = tables.take(desired[code])
        elif code not in desired:
            if not no_delete:
                entries.append(DeleteTicker(stored[code], catalog.counts(code)))
            found = []
        else:
            changes, found = _changes(
                catalog,
                stored[code],
                desired[code],
                tickers.defaults.get(code, {}),
                entities,
                tables,
            )
            entries += changes
        violations += [TickerViolation(code, problem) for problem in found]
    return TickerPlan(tuple(entries), tuple(violations))


def _changes(
    catalog: TickerCatalog,
    stored: Ticker,
    desired: Ticker,
    defaults: Mapping[str, str],
    entities: Mapping[str, ResolvedEntity],
    tables: _DataTables,
) -> tuple[list[TickerPlanEntry], list[str]]:
    """The entries that turn the ticker `stored` into `desired`, which `defaults` gives the
    defaults of, and the problems with them."""
    changes = {
        name: (getattr(stored, name), getattr(desired, name))
        for name in FIELDS
        if getattr(stored, name) != getattr(desired, name)
    }
    added, refused = dimension_changes(stored.dimensions, desired.dimensions)
    frozen = any(name in FROZEN_FIELDS for name in changes)
    has_series = (frozen or bool(added)) and catalog.has_series(stored.code)
    found = []
    if has_series:
        found += frozen_problems(stored, desired)
    elif _point_kind(stored) != _point_kind(desired):
        found += tables.take(desired)
    found += refused
    entries: list[TickerPlanEntry] = [UpdateTicker(stored.code, changes)] if changes else []
    for dimension in added:
        default = defaults.get(dimension.name)
        entries.append(AddDimension(stored.code, dimension, default))
        if default is None and has_series:
            found.append(
                f"the ticker has series, so the new dimension {dimension.name} needs a default"
            )
        elif default is not None and isinstance(dimension, EntityDimension):
            found += _entity_problems(catalog.registry, dimension, default, entities)
    return entries, found


def _entity_problems(
    registry: Registry,
    dimension: EntityDimension,
    key: str,
    entities: Mapping[str, ResolvedEntity],
) -> list[str]:
    """Why the entity `key` can't be a value of `dimension`, as the point writer says it, given
    the registry's `entities` by key."""
    entity = entities.get(key)
    expected = dimension.entity_type_code
    if entity is None:
        return [f"{dimension.name}: there is no entity {key}"]
    if entity.type not in registry.catalog.subtypes(expected):
        return [f"{dimension.name}: {key} is a {entity.type}, not a {expected}"]
    return []


class _DataTables:
    """The kinds of point that the data tables hold, as the plan leaves them: those that exist,
    and those that the tickers the plan creates or moves would create."""

    def __init__(self, catalog: TickerCatalog) -> None:
        self.data_tables = catalog.data_tables
        self.kinds: dict[str, PointKind | None] = {}

    def take(self, ticker: Ticker) -> list[str]:
        """Why `ticker`'s points can't go in the data table it names, if they can't. A data table
        that doesn't exist yet takes the kind of the first ticker naming it."""
        name = ticker.data_table
        if name not in self.kinds:
            try:
                self.kinds[name] = self.data_tables.point_kind(name)
            except ValueError as error:
                return [str(error)]
        kind = self.kinds[name]
        if kind is None:
            self.kinds[name] = PointKind(ticker.value_type, ticker.time_axis_mode)
            return []
        return kind.mismatches(ticker)


def _point_kind(ticker: Ticker) -> tuple[str, str, str]:
    """Where `ticker`'s points are stored, and what they are."""
    return ticker.data_table, ticker.value_type, ticker.time_axis_mode
