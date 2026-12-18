"""`combupy apply [FOLDER...] [--execute] [--no-delete] [--json]`: the plan that makes the registry
match dataset folders, carried out with `--execute`.

With no folder, the command applies every dataset folder in DATA_DIR, and the ticker files there
(`tickers.tsv` and `ticker_dimensions.tsv`, see `combupy.timeseries.ticker_files`), if any; with
neither, it is a usage error (exit 2), as ticker files are while time series are off. Given
folders, it applies only those, and leaves the tickers alone. It reads every folder
(`combupy.data_contract.read_folder`) and the ticker files, and refuses them all, with exit 1 and
every problem listed, if any of them has a problem or two folders are the same dataset. Then it
syncs their desired states as one write (`combupy.sync.sync_all`): the rules check the registry as
all the folders leave it, so folders may reference each other's entities, in any order. Then, in
the same transaction, it makes the tickers match the ticker files
(`combupy.timeseries.ticker_plan`), so that an entity dimension's default may name a key that a
folder claims. Without `--execute` nothing changes; `--no-delete` keeps the versions the folders
leave out, but for those a folder replaces with a version of the same fact that overlaps them,
and the tickers that the ticker files leave out. A plan that breaks a rule changes nothing and
exits 1 with every violation, each under the dataset that holds the broken fact (which may be a
dataset the command doesn't apply), or under its ticker's code for a change of a ticker that the
ticker plan can't make.

The text output gives each dataset's plan: a line counting its inserts, closes and deletes, with
its priority change, then its entries kind of fact by kind, `+` an insert, `~` a close (the old
period, then the new one) and `-` a delete, then the entities it creates and removes. The ticker
plan follows: a line counting its entries, then a line per entry, `+` a ticker created or a
dimension added (with its default), `~` a ticker's fields updated (old → new) and `-` a ticker
deleted, with how many series and points go with it. Violations go to stderr. The JSON output is
`{"executed", "plans", "tickers", "violations"}`: each plan holds its dataset, its `inserts`,
`closes` and `deletes` by kind of fact (versions as `combupy show` prints them, a close with its
new `end`), `created`, `removed` and `priority_change` (`{"old", "new"}` or null); `tickers`
(null when the command doesn't cover the ticker files) holds the ticker plan's `creates`,
`updates`, `added_dimensions` and `deletes` (see `combupy.cli.tickers`); each violation its
`dataset`, or its `ticker`, and `message`.
"""

from __future__ import annotations

import argparse
import dataclasses
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from combupy.cli import tickers as ticker_output
from combupy.cli.base import BaseCommand, CommandError
from combupy.cli.commands.show import describe
from combupy.cli.output import (
    fact_json,
    period_text,
    print_json,
    shown_path,
    values_text,
)
from combupy.conf import Settings
from combupy.data_contract import FolderReading, dataset_folders, read_folder
from combupy.facts import Claim, DesiredState, RelationVersion
from combupy.json_values import json_value
from combupy.periods import Period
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

if TYPE_CHECKING:
    from combupy.timeseries.ticker_files import DesiredTickers, TickerFilesReading
    from combupy.timeseries.ticker_plan import TickerPlan, TickerViolation, TickerViolationError

DATA_ERROR = 1

OPS: dict[type, str] = {Insert: "inserts", Close: "closes", Delete: "deletes"}
"""The plan entries of each class, as a plan's JSON object names them."""


class Command(BaseCommand):
    help = (
        "Show the plan that makes the registry match dataset folders, and the tickers match the"
        " ticker files (every dataset folder in the data folder, and its ticker files, by"
        " default); carry it out with --execute."
    )

    def add_arguments(self, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "folders",
            metavar="FOLDER",
            nargs="*",
            type=Path,
            help=(
                "a dataset folder (default: every dataset folder in DATA_DIR, and the ticker"
                " files there)"
            ),
        )
        parser.add_argument("--execute", action="store_true", help="carry out the plan")
        parser.add_argument(
            "--no-delete",
            action="store_true",
            help=(
                "keep the versions the folders no longer state, and the tickers the ticker files"
                " no longer declare, instead of deleting them"
            ),
        )
        parser.add_argument("--json", action="store_true", help="print JSON")

    def handle(self, args: argparse.Namespace, settings: Settings) -> int | None:
        tickers_folder = ticker_output.ticker_files(args.folders, settings)
        folders = args.folders or [shown_path(f) for f in dataset_folders(settings.DATA_DIR)]
        if not folders and tickers_folder is None:
            raise CommandError(
                "there is no dataset folder (a folder with a _dataset.tsv) in"
                f" {shown_path(settings.DATA_DIR)}: give the folders to apply, or set DATA_DIR"
            )
        readings = [read_folder(folder) for folder in folders]
        tickers = None if tickers_folder is None else read_tickers(tickers_folder)
        problems = [problem for reading in readings for problem in reading.problems]
        if tickers is not None and tickers.problems:
            what = "the folders and the ticker files" if problems else "the ticker files"
            problems += tickers.problems
        else:
            what = "the folders"
        if problems:
            count = "a problem" if len(problems) == 1 else f"{len(problems)} problems"
            lines = "".join(f"\n  {problem}" for problem in problems)
            raise CommandError(f"{what} have {count}, so nothing has changed:{lines}", DATA_ERROR)
        states = [reading.desired_state() for reading in readings]
        if repeated := repeated_datasets(readings):
            raise CommandError(f"{'; '.join(repeated)}, so nothing has changed", DATA_ERROR)
        desired = None if tickers is None else tickers.desired_tickers()
        plans, ticker_plan, violations = apply(
            states, desired, execute=args.execute, no_delete=args.no_delete
        )
        executed = any(plan.executed for plan in plans) or (
            ticker_plan is not None and ticker_plan.executed
        )
        if args.json:
            print_json(as_json(plans, ticker_plan, violations, executed, settings.TIME_ZONE))
            return DATA_ERROR if violations else 0
        print_text(plans, settings.TIME_ZONE)
        if ticker_plan is not None:
            ticker_output.print_ticker_plan(ticker_plan)
        if violations:
            count = "a rule" if len(violations) == 1 else f"{len(violations)} rules"
            lines = "".join(f"\n  {violation}" for violation in violations)
            raise CommandError(
                f"the plan breaks {count}, so nothing has changed:{lines}", DATA_ERROR
            )
        print()
        if executed:
            print("The plan is carried out.")
        else:
            print("Nothing has changed: run apply with --execute to carry out the plan.")
        return 0


def read_tickers(folder: Path) -> TickerFilesReading:
    """Read the ticker files in `folder`, the data folder."""
    from combupy.timeseries.ticker_files import read_ticker_files  # Needs Pydantic.

    return read_ticker_files(folder)


def apply(
    states: Sequence[DesiredState],
    tickers: DesiredTickers | None,
    *,
    execute: bool,
    no_delete: bool,
) -> tuple[list[Plan], TickerPlan | None, list[Violation | TickerViolation]]:
    """Sync the datasets' desired `states`, then make the tickers match `tickers` (unless
    None), in one transaction that changes nothing unless `execute`. Returns the datasets'
    plans, the ticker plan, and every violation, which leaves everything unchanged."""
    refusals: tuple[type[RuleViolationError | TickerViolationError], ...]
    if tickers is None:
        refusals = (RuleViolationError,)

        def write(dry_run: bool) -> tuple[list[Plan], TickerPlan | None]:
            return sync_all(states, dry_run=dry_run, no_delete=no_delete), None

    else:
        from combupy.timeseries.ticker_plan import (  # Needs Pydantic.
            TickerViolationError,
            sync_with_tickers,
        )

        refusals = (RuleViolationError, TickerViolationError)

        def write(dry_run: bool) -> tuple[list[Plan], TickerPlan | None]:
            return sync_with_tickers(states, tickers, dry_run=dry_run, no_delete=no_delete)

    try:
        plans, ticker_plan = write(dry_run=not execute)
        refused = None
    except refusals as error:
        # Nothing changed: plan again, to show what the violations refuse.
        plans, ticker_plan = write(dry_run=True)
        refused = error
    dataset_violations: Sequence[Violation] = plans[0].violations if plans else ()
    ticker_violations: Sequence[TickerViolation] = ticker_plan.violations if ticker_plan else ()
    if isinstance(refused, RuleViolationError):
        dataset_violations = refused.violations
    elif refused is not None:
        ticker_violations = refused.violations
    return plans, ticker_plan, [*dataset_violations, *ticker_violations]


def repeated_datasets(readings: Sequence[FolderReading]) -> list[str]:
    """A message for each dataset that several of the folders read in `readings` state."""
    folders: dict[str, list[str]] = {}
    for reading in readings:
        key = reading.desired_state().dataset.key
        folders.setdefault(key, []).append(str(reading.folder))
    return [
        f"{', '.join(paths[:-1])} and {paths[-1]} are {'both' if len(paths) == 2 else 'all'}"
        f" the dataset {key}"
        for key, paths in folders.items()
        if len(paths) > 1
    ]


def as_json(
    plans: Sequence[Plan],
    ticker_plan: TickerPlan | None,
    violations: Sequence[Violation | TickerViolation],
    executed: bool,
    time_zone: str,
) -> dict[str, object]:
    """Each dataset's plan, the ticker plan and the write's violations as a JSON object."""
    return {
        "executed": executed,
        "plans": [plan_json(plan, time_zone) for plan in plans],
        "tickers": None if ticker_plan is None else ticker_output.ticker_plan_json(ticker_plan),
        "violations": [violation_json(violation) for violation in violations],
    }


def violation_json(violation: Violation | TickerViolation) -> dict[str, object]:
    """A violation as a JSON object: the dataset holding the broken fact, or the ticker the
    refused change is of, and the message."""
    if isinstance(violation, Violation):
        return {"dataset": violation.dataset, "message": violation.message}
    return {"ticker": violation.ticker, "message": violation.message}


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


SIGNS: dict[type, str] = {Insert: "+", Close: "~", Delete: "-"}
"""How a line of the text output marks each kind of plan entry."""

DESCRIPTIONS: Mapping[type, Callable[[Any, str], str]] = {
    Claim: lambda claim, time_zone: f"{claim.name} ({claim.type_code})",
    RelationVersion: lambda relation, time_zone: (
        values_text(relation.columns, time_zone) or "no values"
    ),
}
"""How the text output describes a version of each kind of fact, given the project's time zone,
where it says more than `combupy show` does."""


def print_text(plans: Sequence[Plan], time_zone: str) -> None:
    """Print each dataset's plan: a line of counts, then its entries kind by kind of fact."""
    kinds = fact_kinds()
    for plan in plans:
        print(f"{plan.dataset}: {summary(plan)}")
        by_kind: dict[str, list[PlanEntry]] = {}
        for entry in plan.entries:
            by_kind.setdefault(kinds[type(entry.fact)], []).append(entry)
        for kind in kinds.values():
            if kind in by_kind:
                print(f"  {kind}:")
                for entry in by_kind[kind]:
                    print(f"    {entry_text(entry, time_zone)}")
        if plan.created:
            print(f"  creates {', '.join(plan.created)}")
        if plan.removed:
            print(f"  removes {', '.join(plan.removed)}")


def summary(plan: Plan) -> str:
    """What a plan does, counted: its inserts, closes and deletes, and its priority change."""
    parts = []
    for op in ("insert", "close", "delete"):
        count = sum(entry.op == op for entry in plan.entries)
        if count:
            parts.append(f"{count} {op}{'' if count == 1 else 's'}")
    if (change := plan.priority_change) is not None:
        parts.append(f"priority {change.old} → {change.new}")
    return ", ".join(parts) or "nothing to change"


def entry_text(entry: PlanEntry, time_zone: str) -> str:
    """A plan entry as a line: its sign, the version's subject, what it says, and its period
    (a close's period, then the period it closes to)."""
    fact = entry.fact
    description = DESCRIPTIONS.get(type(fact), describe)(fact, time_zone)
    period = period_text(fact.period, time_zone)
    if isinstance(entry, Close):
        period += f" → {period_text(Period(fact.period.start, entry.end), time_zone)}"
    return f"{SIGNS[type(entry)]} {fact.subject}  {description}  {period}"
