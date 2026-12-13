"""Running a sync: desired state, then plan, then (unless it is a dry run) execution.

`sync` takes a desired state as given. `sync_with` makes it from the registry's state inside the
sync's lock, which is how versioned writes (`combupy.sync.writes`) change a dataset's facts as they
stand: whatever makes the desired state, the plan, the rules and the execution are the same.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable

from combupy.facts import Dataset, DesiredState
from combupy.registry import current
from combupy.rules import RuleViolationError, Violation, check
from combupy.state import RegistryState
from combupy.sync.normalize import normalize
from combupy.sync.plan import Plan, PriorityChange, diff, keep_left_out
from combupy.sync.store import Store

type DesiredStateOf = Callable[[RegistryState], tuple[DesiredState, list[Violation]]]
"""What makes a dataset's desired state from the registry's state, with the violations met on the
way."""


def sync(desired: DesiredState, *, dry_run: bool = False, no_delete: bool = False) -> Plan:
    """Make the dataset's facts in the registry match `desired`, and return the plan carried out.

    Raises `RuleViolationError` with every violation, changing nothing, when the result would
    break the registry's rules. With `dry_run`, changes nothing and returns the plan with its
    violations instead. With `no_delete`, the facts that `desired` leaves out stay, and the rules
    check the registry with them.
    """
    return sync_with(lambda state: (desired, []), dry_run=dry_run, no_delete=no_delete)


def sync_with(
    desired_of: DesiredStateOf, *, dry_run: bool = False, no_delete: bool = False
) -> Plan:
    """Sync a dataset to the desired state that `desired_of` makes of the registry's state.

    `desired_of` runs inside the sync's lock, on the state the sync loaded. Its violations are
    reported with the sync's own. Otherwise this is `sync`.
    """
    registry = current()
    with registry.engine.connect() as connection, connection.begin() as transaction:
        store = Store(connection, registry.tables)
        store.lock()
        state, stored = store.load()
        desired, violations = desired_of(state)
        normalized, problems = normalize(desired, registry.settings.TIME_ZONE, registry.catalog)
        violations = [*violations, *problems]
        dataset = desired.dataset
        before = state.datasets.get(dataset.key)
        entries = diff(before.facts() if before else (), normalized.facts())
        if no_delete:
            entries, kept = keep_left_out(entries, normalized.facts())
            normalized = normalized.with_facts([*kept, *normalized.facts()])
        result = state.replace(normalized)
        violations += check(result, registry.catalog, before=state)
        resolved = result.entities()
        plan = Plan(
            dataset=dataset.key,
            entries=tuple(entries),
            created=tuple(sorted(resolved.keys() - stored.keys())),
            removed=tuple(sorted(stored.keys() - resolved.keys())),
            priority_change=_priority_change(before.dataset if before else None, dataset),
            violations=tuple(violations),
        )
        if violations and not dry_run:
            raise RuleViolationError(violations)
        if dry_run:
            transaction.rollback()
            return plan
        store.write(normalized.dataset, plan, stored, resolved)
    return dataclasses.replace(plan, executed=True)


def _priority_change(before: Dataset | None, after: Dataset) -> PriorityChange | None:
    if before is None or before.priority == after.priority:
        return None
    return PriorityChange(before.priority, after.priority)
