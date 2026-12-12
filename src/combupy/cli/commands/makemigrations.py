"""`combupy makemigrations [-m MESSAGE] [--check]`: write a migration for the catalog's changes."""

from __future__ import annotations

import argparse

from combupy.cli.base import BaseCommand
from combupy.conf import Settings
from combupy.registry import current
from combupy.schema import make_migrations, pending_changes


class Command(BaseCommand):
    help = "Write a migration for the catalog's changes, or check that there are none."

    def add_arguments(self, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("-m", "--message", help="what the migration does")
        parser.add_argument(
            "--check",
            action="store_true",
            help="write nothing, and exit 1 if the catalog has changes that no migration holds",
        )

    def handle(self, args: argparse.Namespace, settings: Settings) -> int | None:
        if args.check:
            changes = pending_changes(current())
            if not changes:
                print("No changes detected.")
                return 0
            print("The catalog has changes that no migration holds (run combupy makemigrations):")
            for change in changes:
                print(f"  {change}")
            return 1
        path = make_migrations(current(), args.message)
        if path is None:
            print("No changes detected.")
        else:
            print(f"Wrote {path.relative_to(settings.root)}")
        return 0
