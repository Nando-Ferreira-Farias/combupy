"""Running a sync: desired state, then plan, then (unless it is a dry run) execution.

`sync` takes a desired state as given. `sync_with` makes it from the registry's state inside the
sync's lock, which is how versioned writes (`combupy.sync.writes`) change a dataset's facts as they
stand: whatever makes the desired state, the plan, the rules and the execution are the same.

`sync_all` syncs several datasets as one write: one lock, one check of the rules on the state they
leave together, one transaction. Datasets that reference each other's entities, such as a source
placing its communes under a curated dataset's provinces, then sync in any order, and a broken
rule in any of them changes none.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence

import sqlalchemy as sa

from combupy.facts import Dataset, DesiredState
from combupy.registry import Registry, current
from combupy.rules import RuleViolationError, Violation, check
from combupy.state import RegistryState, ResolvedEntity
from combupy.sync.normalize import normalize
from combupy.sync.plan import Plan, PriorityChange, keep_left_out, plan_entries
from combupy.sync.store import Store

type DesiredStateOf = Callable[[RegistryState], tuple[DesiredState, list[Violation]]]
"""What makes a dataset's desired state from the registry's state, with the violations met on the
way."""

type DesiredStatesOf = Callable[[RegistryState], tuple[Sequence[DesiredState], list[Violation]]]
"""What makes the desired states of the datasets a write syncs, from the registry's state."""

type AfterWrite = Callable[[sa.Connection, Mapping[str, ResolvedEntity]], None]
"""What runs in a write's transaction after it, on its connection, given the entities as the write
leaves them, resolved, by key."""


def sync(desired: DesiredState, *, dry_run: bool = False, no_delete: bool = False) -> Plan:
    """Make the dataset's facts in the registry match `desired`, and return the plan carried out.

    Raises `RuleViolationError` with every violation, changing nothing, when the result would
    break the registry's rules. With `dry_run`, changes nothing and returns the plan with its
    violations instead. With `no_delete`, the versions that `desired` leaves out stay, and the
    rules check the registry with them: only those it replaces with a version of the same fact
    that overlaps them go (see `combupy.sync.plan.keep_left_out`).
    """
    return sync_with(lambda state: (desired, []), dry_run=dry_run, no_delete=no_delete)


def sync_all(
    desired: Iterable[DesiredState],
    *,
    dry_run: bool = False,
    no_delete: bool = False,
    after_write: AfterWrite | None = None,
) -> list[Plan]:
    """Sync several datasets as one write, and return each one's plan, in the order given.

    The rules check the registry as all the datasets leave it, so a dataset may reference entities
    that another one claims, in any order. A broken rule in any of them changes nothing: this
    raises `RuleViolationError` with every violation, or, with `dry_run`, returns plans that each
    list every violation of the write. Each plan lists the entities created that its dataset
    claims, and those removed that it claimed. Otherwise as `sync`.

    `after_write` runs in the write's transaction, inside its lock, once the plans are carried out
    (with `dry_run`, instead), even with no desired state: so `apply` changes tickers in the same
    transaction as datasets. Whatever it raises changes nothing. It doesn't run when the write
    breaks a rule and isn't a dry run.

    Raises `ValueError` if two desired states are of the same dataset.
    """
    states = list(desired)
    keys = [state.dataset.key for state in states]
    if repeated := sorted({key for key in keys if keys.count(key) > 1}):
        raise ValueError(f"more than one desired state of {', '.join(repeated)}")
    if not states and after_write is None:
        return []
    return _sync(
        lambda state: (states, []), dry_run=dry_run, no_delete=no_delete, after_write=after_write
    )


def sync_with(
    desired_of: DesiredStateOf, *, dry_run: bool = False, no_delete: bool = False
) -> Plan:
    """Sync a dataset to the desired state that `desired_of` makes of the registry's state.

    `desired_of` runs inside the sync's lock, on the state the sync loaded. Its violations are
    reported with the sync's own. Otherwise this is `sync`.
    """

    def desired_states_of(state: RegistryState) -> tuple[list[DesiredState], list[Violation]]:
        desired, violations = desired_of(state)
        return [desired], violations

    [plan] = _sync(desired_states_of, dry_run=dry_run, no_delete=no_delete)
    return plan


def _sync(
    desired_of: DesiredStatesOf,
    *,
    dry_run: bool,
    no_delete: bool,
    after_write: AfterWrite | None = None,
) -> list[Plan]:
    """Sync the datasets whose desired states `desired_of` makes, as one write, then run
    `after_write` (see `sync_all`)."""
    registry = current()
    with registry.engine.connect() as connection, connection.begin() as transaction:
        store = Store(connection, registry.tables)
        store.lock()
        state, stored = store.load()
        desired_states, violations = desired_of(state)
        result = state
        changes = []
        for desired in desired_states:
            normalized, problems = normalize(desired, registry.settings.TIME_ZONE, registry.catalog)
            violations = [*violations, *problems]
            before = state.datasets.get(desired.dataset.key)
            entries = plan_entries(before.facts() if before else (), normalized.facts())
            if no_delete:
                entries, kept = keep_left_out(entries, normalized.facts())
                normalized = normalized.with_facts([*kept, *normalized.facts()])
            result = result.replace(normalized)
            changes.append((before, normalized, entries))
        resolved = result.entities(registry.catalog)
        created = resolved.keys() - stored.keys()
        removed = stored.keys() - resolved.keys()
        violations += check(
            result,
            registry.catalog,
            before=state,
            series_tickers=_series_tickers(connection, registry, removed),
        )
        plans = [
            Plan(
                dataset=normalized.dataset.key,
                entries=tuple(entries),
                created=tuple(sorted(created & _claimed(normalized))),
                removed=tuple(sorted(removed & _claimed(before))),
                priority_change=_priority_change(
                    before.dataset if before else None, normalized.dataset
                ),
                violations=tuple(violations),
            )
            for before, normalized, entries in changes
        ]
        if violations and not dry_run:
            raise RuleViolationError(violations)
        if not dry_run:
            store.write(
                [
                    (normalized.dataset, plan)
                    for (_, normalized, _), plan in zip(changes, plans, strict=True)
                ],
                stored,
                resolved,
            )
        if after_write is not None:
            after_write(connection, resolved)
        if dry_run:
            transaction.rollback()
            return plans
    return [dataclasses.replace(plan, executed=True) for plan in plans]


def _series_tickers(
    connection: sa.Connection, registry: Registry, keys: Collection[str]
) -> dict[str, list[str]]:
    """The codes of the tickers whose series use each of the entities `keys`, by key, read in
    the sync's transaction: none when time series are off."""
    if not keys or not registry.settings.TIMESERIES:
        return {}
    from combupy.timeseries.store import TickerStore  # Only time series need its packages.

    return TickerStore(connection, registry).tickers_using(keys)


def _claimed(desired: DesiredState | None) -> set[str]:
    """The keys of the entities that `desired` claims."""
    return {claim.key for claim in desired.claims} if desired else set()


def _priority_change(before: Dataset | None, after: Dataset) -> PriorityChange | None:
    if before is None or before.priority == after.priority:
        return None
    return PriorityChange(before.priority, after.priority)
