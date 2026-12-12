"""Running a sync: desired state, then plan, then (unless it is a dry run) execution."""

from __future__ import annotations

import dataclasses

from combupy.facts import DesiredState
from combupy.registry import current
from combupy.rules import RuleViolationError, check
from combupy.sync.normalize import normalize
from combupy.sync.plan import Plan, diff
from combupy.sync.store import Store


def sync(desired: DesiredState, *, dry_run: bool = False) -> Plan:
    """Make the dataset's facts in the registry match `desired`, and return the plan carried out.

    Raises `RuleViolationError` with every violation, changing nothing, when the result would
    break the registry's rules. With `dry_run`, changes nothing and returns the plan with its
    violations instead.
    """
    registry = current()
    with registry.engine.connect() as connection, connection.begin() as transaction:
        store = Store(connection, registry.tables)
        store.lock()
        state, stored = store.load()
        normalized, violations = normalize(desired, registry.settings.TIME_ZONE)
        before = state.datasets.get(desired.dataset.key)
        result = state.replace(normalized)
        violations += check(result, registry.catalog)
        resolved = result.entities()
        plan = Plan(
            dataset=desired.dataset.key,
            entries=tuple(diff(before.claims if before else (), normalized.claims)),
            created=tuple(sorted(resolved.keys() - stored.keys())),
            removed=tuple(sorted(stored.keys() - resolved.keys())),
            violations=tuple(violations),
        )
        if violations and not dry_run:
            raise RuleViolationError(violations)
        if dry_run:
            transaction.rollback()
            return plan
        store.write(normalized, plan, stored, resolved)
    return dataclasses.replace(plan, executed=True)
