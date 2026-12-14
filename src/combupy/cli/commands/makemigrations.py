"""`combupy makemigrations [-m MESSAGE] [--check]`: write a migration for the catalog's changes.

The command compares the catalog with what the migrations make of a database, and writes a
migration into MIGRATIONS_DIR for every difference: the tables, the exclusion constraints, and the
catalog's rows (entity types, hierarchies, hierarchy rules and codes). It prints `Wrote <path>`, or
`No changes detected.` The file is named after its revision and its message (`-m`, default
`initial` for the project's first migration and `catalog changes` after it). Review it before you
run `combupy migrate`.

With `--check`, it writes nothing: it prints the changes that no migration holds and exits 1, or
prints `No changes detected.` and exits 0, so that CI catches a forgotten migration.

It needs a database, though not an up-to-date one: it migrates a throwaway schema to compare, then
rolls it back. It compares the registry schema only: time series (TIMESERIES_SCHEMA) are data, so
they need no migration of the project's.
"""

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
