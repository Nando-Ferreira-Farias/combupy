"""`combupy migrate [TARGET]`: apply combupy's core migrations, then the project's.

The command brings the database at DATABASE_URL up to date, in one transaction: first combupy's
own core migrations, then the project's, from MIGRATIONS_DIR. A fresh database needs no
preparation: the registry schema (REGISTRY_SCHEMA) and the `btree_gist` extension are created when
they are missing. It prints `Applied <revision>: <message>` for each migration it applies, or
`No migrations to apply.`

With TIMESERIES on, it first creates the `timescaledb` extension when it is missing, and after
combupy's core migrations applies combupy's time-series migrations, which make the time-series
catalog (tickers, their dimensions and their series) in TIMESERIES_SCHEMA. When the database can't
have TimescaleDB, it stops with a message saying why, changes nothing, and exits 1.

With a TARGET, the project's migrations go to that migration instead, as Django's `migrate` does
with a migration's name: the target is a project migration's revision, or the start of one (as
`makemigrations` names the migration's file). Migrations up to it that the database lacks are
applied, and those after it unapplied, each printed `Unapplied <revision>: <message>`. The target
`zero` unapplies every project migration. combupy's core migrations are brought up to date
whatever the target, and never unapplied. A target that is no project migration, or the start of
more than one, is a usage error (exit 2).
"""

from __future__ import annotations

import argparse

from combupy.cli.base import BaseCommand, CommandError
from combupy.conf import Settings
from combupy.registry import current
from combupy.schema import ZERO, MigrationTargetError, TimescaleDBError, migrate


class Command(BaseCommand):
    help = "Bring the database up to date: combupy's core migrations, then the project's."

    def add_arguments(self, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "target",
            metavar="TARGET",
            nargs="?",
            help=(
                "the project migration to migrate to, as its revision or the start of it,"
                f" unapplying the migrations after it; {ZERO} unapplies them all"
                " (default: the latest)"
            ),
        )

    def handle(self, args: argparse.Namespace, settings: Settings) -> int | None:
        try:
            changed = migrate(current(), args.target)
        except MigrationTargetError as error:
            raise CommandError(str(error)) from None
        except TimescaleDBError as error:
            raise CommandError(str(error), exit_code=1) from None
        for migration in changed:
            verb = "Applied" if migration.applied else "Unapplied"
            print(f"{verb} {migration.revision}: {migration.message}")
        if not changed:
            print("No migrations to apply.")
        return 0
