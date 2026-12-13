"""Running a sync: desired state, then plan, then (unless it is a dry run) execution."""

from __future__ import annotations

import dataclasses

from combupy.facts import Dataset, DesiredState
from combupy.registry import current
from combupy.rules import RuleViolationError, check
from combupy.sync.normalize import normalize
from combupy.sync.plan import Plan, PriorityChange, diff, keep_left_out
from combupy.sync.store import Store


def sync(desired: DesiredState, *, dry_run: bool = False, no_delete: bool = False) -> Plan:
    """Make the dataset's facts in the registry match `desired`, and return the plan carried out.

    Raises `RuleViolationError` with every violation, changing nothing, when the result would
    break the registry's rules. With `dry_run`, changes nothing and returns the plan with its
    violations instead. With `no_delete`, the facts that `desired` leaves out stay, and the rules
    check the registry with them.
    """
    registry = current()
    with registry.engine.connect() as connection, connection.begin() as transaction:
        store = Store(connection, registry.tables)
        store.lock()
        state, stored = store.load()
        normalized, violations = normalize(desired, registry.settings.TIME_ZONE, registry.catalog)
        before = state.datasets.get(desired.dataset.key)
        entries = diff(before.facts() if before else (), normalized.facts())
        if no_delete:
            entries, kept = keep_left_out(entries, normalized.facts())
            normalized = normalized.with_facts([*kept, *normalized.facts()])
        result = state.replace(normalized)
        violations += check(result, registry.catalog, before=state)
        resolved = result.entities()
        plan = Plan(
            dataset=desired.dataset.key,
            entries=tuple(entries),
            created=tuple(sorted(resolved.keys() - stored.keys())),
            removed=tuple(sorted(stored.keys() - resolved.keys())),
            priority_change=_priority_change(before.dataset if before else None, desired.dataset),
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
