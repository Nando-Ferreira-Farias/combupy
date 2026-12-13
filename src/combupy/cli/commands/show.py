"""`combupy show <KEY> [--as-of T] [--json]`: an entity's facts from every dataset, with the ones
readers see at the instant marked."""

from __future__ import annotations

import argparse

from combupy.cli.base import BaseCommand, CommandError
from combupy.cli.output import fact_json, json_value, print_json
from combupy.conf import Settings
from combupy.entity_facts import EntityFacts, entity_facts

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
            shown = entity_facts(args.key, args.as_of)
        except LookupError as error:
            raise CommandError(str(error), exit_code=DATA_ERROR) from None
        print_json(as_json(shown, settings.TIME_ZONE))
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
