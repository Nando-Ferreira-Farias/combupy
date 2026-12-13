"""`combupy apply [FOLDER...] [--execute] [--no-delete] [--json]`: the plan that makes the registry
match dataset folders, carried out with `--execute`.

The command reads every folder (`combupy.data_contract.read_folder`), refusing them all if any has
a problem, and syncs their desired states as one write (`combupy.sync.sync_all`), so that folders
may reference each other's entities in any order.
"""

from __future__ import annotations

import argparse
import dataclasses
from collections.abc import Sequence
from pathlib import Path

from combupy.cli.base import BaseCommand
from combupy.cli.output import fact_json, json_value, print_json
from combupy.conf import Settings
from combupy.data_contract import dataset_folders, read_folder
from combupy.facts import DesiredState
from combupy.sync import (
    Close,
    Delete,
    Insert,
    Plan,
    PlanEntry,
    RuleViolationError,
    Violation,
    sync_all,
)

DATA_ERROR = 1

OPS: dict[type, str] = {Insert: "inserts", Close: "closes", Delete: "deletes"}
"""The plan entries of each class, as a plan's JSON object names them."""


class Command(BaseCommand):
    help = (
        "Show the plan that makes the registry match dataset folders (every dataset folder in"
        " the data folder by default); carry it out with --execute."
    )

    def add_arguments(self, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "folders",
            metavar="FOLDER",
            nargs="*",
            type=Path,
            help="a dataset folder (default: every dataset folder in DATA_DIR)",
        )
        parser.add_argument("--execute", action="store_true", help="carry out the plan")
        parser.add_argument(
            "--no-delete",
            action="store_true",
            help="keep the facts the folders no longer state, instead of deleting them",
        )
        parser.add_argument("--json", action="store_true", help="print JSON")

    def handle(self, args: argparse.Namespace, settings: Settings) -> int | None:
        folders = args.folders or dataset_folders(settings.DATA_DIR)
        states = [read_folder(folder).desired_state() for folder in folders]
        try:
            plans = sync_all(states, dry_run=not args.execute, no_delete=args.no_delete)
            violations = [violation for plan in plans[:1] for violation in plan.violations]
        except RuleViolationError as error:
            # Nothing changed: plan again, to show what the violations refuse.
            plans = sync_all(states, dry_run=True, no_delete=args.no_delete)
            violations = error.violations
        executed = any(plan.executed for plan in plans)
        print_json(as_json(plans, violations, executed, settings.TIME_ZONE))
        return DATA_ERROR if violations else 0


def as_json(
    plans: Sequence[Plan], violations: Sequence[Violation], executed: bool, time_zone: str
) -> dict[str, object]:
    """Each dataset's plan and the write's violations as a JSON object."""
    return {
        "executed": executed,
        "plans": [plan_json(plan, time_zone) for plan in plans],
        "violations": [
            {"dataset": violation.dataset, "message": violation.message} for violation in violations
        ],
    }


def plan_json(plan: Plan, time_zone: str) -> dict[str, object]:
    """A dataset's plan as a JSON object: its entries by op, then by kind of fact."""
    kinds = fact_kinds()
    entries: dict[str, dict[str, list[object]]] = {
        op: {kind: [] for kind in kinds.values()} for op in OPS.values()
    }
    for entry in plan.entries:
        entries[OPS[type(entry)]][kinds[type(entry.fact)]].append(entry_json(entry, time_zone))
    change = plan.priority_change
    return {
        "dataset": plan.dataset,
        **entries,
        "created": list(plan.created),
        "removed": list(plan.removed),
        "priority_change": None if change is None else {"old": change.old, "new": change.new},
    }


def fact_kinds() -> dict[type, str]:
    """The name of each kind of fact, as the `DesiredState` field holding it, by its class."""
    return {f.metadata["facts"]: f.name for f in dataclasses.fields(DesiredState) if f.metadata}


def entry_json(entry: PlanEntry, time_zone: str) -> dict[str, object]:
    """A plan entry as a JSON object: the version's fields, and a close's new end."""
    fact = fact_json(entry.fact, time_zone)
    if isinstance(entry, Close):
        return {**fact, "end": json_value(entry.end, time_zone)}
    return fact
