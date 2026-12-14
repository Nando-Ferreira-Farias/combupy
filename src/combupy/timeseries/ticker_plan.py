"""The ticker plan: what makes the tickers match the ticker files, shown before it is carried out,
as a sync's plan is (`combupy apply`).

`plan_tickers` compares the tickers the files declare (`DesiredTickers`) with the database's,
ticker by ticker, in the order of their codes:

- a ticker only the files declare: a create;
- a ticker both hold: an update of the fields that differ, and an added dimension for each
  dimension the files append, with its default;
- a ticker only the database holds: a delete, with how many series and points go with it (none
  with `no_delete`).

A change that `update_ticker` refuses is a violation, and every one is reported: a frozen field
of a ticker with series, a dimension removed, renamed, reordered or changed, a dimension added to
a ticker with series without a default, or a data table that holds another kind of point. So is
an entity dimension's default that isn't an entity of the dimension's type, wherever the files
give it, as `validate` checks it: even one that sets no value, of a dimension the ticker already
has or of a ticker the plan creates.

`sync_with_tickers` syncs datasets and then carries out the ticker plan in the same transaction,
so that an entity dimension's default may name a key that one of the datasets claims, as `apply`
does. A violation in either changes nothing.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

import sqlalchemy as sa

from combupy.facts import DesiredState
from combupy.registry import Registry, current
from combupy.state import ResolvedEntity
from combupy.sync import Plan, sync_all
from combupy.timeseries.definitions import (
    FROZEN_FIELDS,
    Dimension,
    EntityDimension,
    PointKind,
    Ticker,
    TickerError,
    change_problems,
    entity_problem,
)
from combupy.timeseries.store import TickerCounts, TickerStore
from combupy.timeseries.ticker_files import DesiredTickers

UPDATABLE_FIELDS = ("name", "description", "unit", "value_type", "time_axis_mode", "data_table")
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
    """What making the tickers match the ticker files does, or would do."""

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
    tickers match `tickers`, in the same transaction, and return the datasets' plans and the
    ticker plan.

    An entity dimension's default may name a key that one of the datasets claims. With
    `no_delete`, the tickers that `tickers` leaves out stay, as do the versions the datasets leave
    out. Raises `RuleViolationError` if the datasets break a rule and `TickerViolationError` if
    the ticker plan has violations, changing nothing. With `dry_run`, changes nothing and returns
    the plans with their violations instead.
    """
    registry = current()
    planned: list[TickerPlan] = []

    def carry_out(connection: sa.Connection, entities: Mapping[str, ResolvedEntity]) -> None:
        planned.append(
            _carry_out(
                TickerStore(connection, registry),
                tickers,
                entities,
                dry_run=dry_run,
                no_delete=no_delete,
            )
        )

    plans = sync_all(desired, dry_run=dry_run, no_delete=no_delete, after_write=carry_out)
    return plans, planned[0]


def _carry_out(
    store: TickerStore,
    tickers: DesiredTickers,
    entities: Mapping[str, ResolvedEntity],
    *,
    dry_run: bool,
    no_delete: bool,
) -> TickerPlan:
    """Plan making `store` match `tickers`, and carry the plan out unless `dry_run`.

    Every ticker the plan may change is locked first, in the order of the codes, before anything
    is created."""
    if not dry_run:
        codes = {ticker.code for ticker in tickers.tickers}
        if not no_delete:
            codes |= {ticker.code for ticker in store.all()}
        for code in sorted(codes):
            store.lock(code)
    plan = plan_tickers(store, tickers, entities, no_delete=no_delete)
    if dry_run:
        return plan
    if plan.violations:
        raise TickerViolationError(plan.violations)
    try:
        for entry in plan.entries:
            match entry:
                case CreateTicker(ticker=ticker):
                    store.create(ticker)
                case UpdateTicker(code=code, changes=changes):
                    store.update(code, {name: new for name, (_, new) in changes.items()})
                case AddDimension(code=code, dimension=dimension, default=default):
                    store.add_dimension(code, dimension, default=default)
                case DeleteTicker(ticker=ticker):
                    store.delete(ticker.code, cascade=True)
    except TickerError as error:
        raise TickerViolationError(
            [TickerViolation(error.ticker, problem) for problem in error.problems]
        ) from error
    return dataclasses.replace(plan, executed=True)


def plan_tickers(
    store: TickerStore,
    tickers: DesiredTickers,
    entities: Mapping[str, ResolvedEntity],
    *,
    no_delete: bool = False,
) -> TickerPlan:
    """The plan that makes `store` match `tickers`, checking the entity dimensions' defaults
    against `entities`, the registry's entities by key, as the write leaves them."""
    stored = {ticker.code: ticker for ticker in store.all()}
    desired = {ticker.code: ticker.normalized() for ticker in tickers.tickers}
    tables = _PlannedDataTables(store)
    entries: list[TickerPlanEntry] = []
    violations: list[TickerViolation] = []
    for code in sorted(stored.keys() | desired.keys()):
        defaults = tickers.defaults.get(code, {})
        if code not in stored:
            entries.append(CreateTicker(desired[code]))
            found = tables.provide(desired[code])
        elif code not in desired:
            if not no_delete:
                entries.append(DeleteTicker(stored[code], store.counts(code)))
            found = []
        else:
            changes, found = _changes(store, stored[code], desired[code], defaults, tables)
            entries += changes
        if code in desired:
            found += _default_problems(store.registry, desired[code], defaults, entities)
        violations += [TickerViolation(code, problem) for problem in found]
    return TickerPlan(tuple(entries), tuple(violations))


def _changes(
    store: TickerStore,
    stored: Ticker,
    desired: Ticker,
    defaults: Mapping[str, str],
    tables: _PlannedDataTables,
) -> tuple[list[TickerPlanEntry], list[str]]:
    """The entries that turn the ticker `stored` into `desired`, which `defaults` gives the
    defaults of, and the problems with them."""
    changes = {
        name: (getattr(stored, name), getattr(desired, name))
        for name in UPDATABLE_FIELDS
        if getattr(stored, name) != getattr(desired, name)
    }
    frozen = any(name in FROZEN_FIELDS for name in changes)
    has_series = (frozen or stored.dimensions != desired.dimensions) and store.has_series(
        stored.code
    )
    added, found = change_problems(stored, desired, defaults, has_series=has_series)
    if not has_series and stored.storage != desired.storage:
        found += tables.provide(desired)
    entries: list[TickerPlanEntry] = [UpdateTicker(stored.code, changes)] if changes else []
    entries += [
        AddDimension(stored.code, dimension, defaults.get(dimension.name)) for dimension in added
    ]
    return entries, found


def _default_problems(
    registry: Registry,
    ticker: Ticker,
    defaults: Mapping[str, str],
    entities: Mapping[str, ResolvedEntity],
) -> list[str]:
    """Why the defaults of `ticker`'s entity dimensions, by dimension name, can't be values of
    them, as the point writer says it, given the registry's `entities` by key."""
    found = []
    for dimension in ticker.dimensions:
        key = defaults.get(dimension.name)
        if key is None or not isinstance(dimension, EntityDimension):
            continue
        entity = entities.get(key)
        entity_type = None if entity is None else entity.type
        if problem := entity_problem(dimension, key, entity_type, registry.catalog):
            found.append(f"{dimension.name}: {problem}")
    return found


class _PlannedDataTables:
    """The kinds of point that the data tables hold, as the plan leaves them: those that exist,
    and those that the tickers the plan creates or moves would create."""

    def __init__(self, store: TickerStore) -> None:
        self.data_tables = store.data_tables
        self.kinds: dict[str, PointKind | None] = {}

    def provide(self, ticker: Ticker) -> list[str]:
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
            self.kinds[name] = ticker.storage.kind
            return []
        return kind.mismatches(ticker.storage)
