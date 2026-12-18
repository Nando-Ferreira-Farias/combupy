"""`combupy show <KEY> [--as-of T] [--json]`: an entity's facts from every dataset, with the ones
readers see at the instant marked.

The command prints `combupy.entity_facts.entity_facts`. The text output starts with the entity's
key, name, type and lifetime, then gives a section for each kind of fact (claims, attributes,
edges, aliases), with a line for each dataset's version: `*` if readers see it at the instant, its
validity period, what it says, and its dataset and priority. The JSON output is an object with the
entity's `key`, `type`, `name`, `lifetime`, `as_of` and `exists`, and a list for each kind of fact:
each version's `dataset`, `priority`, `seen`, its fields, and its `valid` period (`{"from", "to"}`).
Instants are ISO timestamps in TIME_ZONE; in the text, a local midnight is a plain date.

An unknown key exits 1; a `--as-of` that isn't a date or an ISO timestamp exits 2.

Each kind of fact that `EntityFacts` holds gets a section: its versions print as JSON objects of
their fields, and as text through `DESCRIPTIONS`, or as their fields' `name=value` for a kind it
doesn't list.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping
from typing import Any

from combupy.cli.base import BaseCommand, CommandError
from combupy.cli.output import (
    fact_fields,
    fact_json,
    instant_text,
    period_text,
    print_json,
    values_text,
)
from combupy.conf import Settings
from combupy.entity_facts import EntityFacts, entity_facts
from combupy.facts import Alias, AttributeVersion, Claim, Edge, Fact
from combupy.json_values import json_value
from combupy.periods import PeriodError, instant

DATA_ERROR = 1


class Command(BaseCommand):
    help = (
        "Show an entity's claims and every dataset's attribute versions, edges and aliases,"
        " marking the ones readers see at the instant."
    )

    def add_arguments(self, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("key", metavar="KEY", help="the entity's key")
        parser.add_argument(
            "--as-of",
            metavar="T",
            help="the instant to look at: a date (the start of that day in TIME_ZONE) or an ISO"
            " timestamp (default: now)",
        )
        parser.add_argument("--json", action="store_true", help="print JSON")

    def handle(self, args: argparse.Namespace, settings: Settings) -> int | None:
        try:
            at = None if args.as_of is None else instant(args.as_of, settings.TIME_ZONE)
        except PeriodError as error:
            raise CommandError(f"--as-of: {error}") from None
        try:
            shown = entity_facts(args.key, at)
        except LookupError as error:
            raise CommandError(str(error), exit_code=DATA_ERROR) from None
        if args.json:
            print_json(as_json(shown, settings.TIME_ZONE))
        else:
            print_text(shown, settings.TIME_ZONE)
        return 0


def as_json(shown: EntityFacts, time_zone: str) -> dict[str, object]:
    """The entity and its facts as a JSON object."""
    return {
        "key": shown.key,
        "type": shown.type,
        "name": shown.name,
        "lifetime": json_value(shown.lifetime, time_zone),
        "as_of": json_value(shown.instant, time_zone),
        "exists": shown.exists,
        **{
            kind: [
                {
                    "dataset": stated.dataset.key,
                    "priority": stated.dataset.priority,
                    "seen": stated.seen,
                    **fact_json(stated.version, time_zone),
                }
                for stated in versions
            ]
            for kind, versions in shown.facts().items()
        },
    }


def _edge(edge: Edge, time_zone: str) -> str:
    return f"{edge.hierarchy_code}: " + (
        "a root" if edge.parent is None else f"under {edge.parent}"
    )


def _attributes(version: AttributeVersion, time_zone: str) -> str:
    values = values_text(version.attributes, time_zone) or "no values"
    return f"{version.type_code}: {values}"


DESCRIPTIONS: Mapping[type, Callable[[Any, str], str]] = {
    Claim: lambda claim, time_zone: str(claim.name),
    AttributeVersion: _attributes,
    Edge: _edge,
    Alias: lambda alias, time_zone: f"{alias.scheme} {alias.code}",
}
"""How the text output describes a version of each kind of fact, given the project's time zone."""


def describe(fact: Fact, time_zone: str) -> str:
    """What a version of `fact` says, as a line of text names it."""
    description = DESCRIPTIONS.get(type(fact))
    if description is None:
        return values_text(fact_fields(fact), time_zone)
    return description(fact, time_zone)


def print_text(shown: EntityFacts, time_zone: str) -> None:
    """Print the entity, then each kind of fact, with `*` marking the versions readers see."""
    lifetime = period_text(shown.lifetime, time_zone)
    print(f"{shown.key}: {shown.name} ({shown.type}), lifetime {lifetime}")
    at = instant_text(shown.instant, time_zone)
    if shown.exists:
        print(f"As of {at}, readers see the versions marked *.")
    else:
        print(f"As of {at}, it does not exist, so readers see none of its facts.")
    for kind, versions in shown.facts().items():
        print()
        if not versions:
            print(f"{kind}: none")
            continue
        print(f"{kind}:")
        for stated in versions:
            mark = "*" if stated.seen else " "
            period = period_text(stated.version.period, time_zone)
            dataset = f"[{stated.dataset.key}, priority {stated.dataset.priority}]"
            print(f"  {mark} {period}  {describe(stated.version, time_zone)}  {dataset}")
