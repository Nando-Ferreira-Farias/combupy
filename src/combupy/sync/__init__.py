"""Sync: make a dataset's facts in the registry match its desired state, and nothing else::

    from combupy.sync import Claim, Dataset, DesiredState, sync

    plan = sync(DesiredState(Dataset("cl.curated", kind="curated"), claims=[...]))

A sync takes a lock that serializes syncs of the registry (reads carry on), loads the registry's
state, plans the dataset's inserts, closes and deletes (`combupy.sync.plan`), resolves the
entities as the plan would leave them, and checks the rules on that state. With no violation, it
writes the plan and the resolved entities, all in one transaction. The plan also lists the
entities created and removed, and a change of the dataset's priority.

A dataset owns exactly the facts it states: syncing an empty desired state removes them all. With
`no_delete`, the versions the desired state leaves out stay instead.

A `Writer` changes a dataset fact by fact instead (claim, set, move, retire, add or end an alias),
each write a sync of the dataset's facts as they stand with that change (`combupy.sync.writes`)::

    Writer(Dataset("cl.curated", kind="curated")).set("cl.site.s", "2024-03-01", capacity_mw=145)
"""

from combupy.facts import (
    Alias,
    AttributeVersion,
    Claim,
    Dataset,
    DesiredState,
    Edge,
    RelationVersion,
)
from combupy.rules import RuleViolationError, Violation
from combupy.sync.plan import Close, Delete, Insert, Plan, PlanEntry, PriorityChange
from combupy.sync.run import sync, sync_all
from combupy.sync.writes import Writer

__all__ = [
    "Alias",
    "AttributeVersion",
    "Claim",
    "Close",
    "Dataset",
    "Delete",
    "DesiredState",
    "Edge",
    "Insert",
    "Plan",
    "PlanEntry",
    "PriorityChange",
    "RelationVersion",
    "RuleViolationError",
    "Violation",
    "Writer",
    "sync",
    "sync_all",
]
