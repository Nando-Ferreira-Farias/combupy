"""Sync: make a dataset's facts in the registry match its desired state, and nothing else.

    from combupy.sync import Claim, Dataset, DesiredState, sync

    plan = sync(DesiredState(Dataset("cl.curated", kind="curated"), claims=[...]))

A sync takes a lock that serializes syncs of the registry (reads carry on), loads the registry's
state, plans the dataset's inserts, closes and deletes (`combupy.sync.plan`), resolves the
entities as the plan would leave them, and checks the rules on that state. With no violation, it
writes the plan and the resolved entities, all in one transaction.
"""

from combupy.facts import Claim, Dataset, DesiredState
from combupy.rules import RuleViolationError, Violation
from combupy.sync.plan import Close, Delete, Insert, Plan, PlanEntry, PriorityChange
from combupy.sync.run import sync

__all__ = [
    "Claim",
    "Close",
    "Dataset",
    "Delete",
    "DesiredState",
    "Insert",
    "Plan",
    "PlanEntry",
    "PriorityChange",
    "RuleViolationError",
    "Violation",
    "sync",
]
