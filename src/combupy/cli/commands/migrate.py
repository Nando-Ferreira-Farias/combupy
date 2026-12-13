"""`combupy migrate`: apply combupy's core migrations, then the project's.

The command brings the database at DATABASE_URL up to date, in one transaction: first combupy's
own core migrations, then the project's, from MIGRATIONS_DIR. A fresh database needs no
preparation: the registry schema (REGISTRY_SCHEMA) and the `btree_gist` extension are created when
they are missing. It prints `Applied <revision>: <message>` for each migration it applies, or
`No migrations to apply.`
"""

from __future__ import annotations

import argparse

from combupy.cli.base import BaseCommand
from combupy.conf import Settings
from combupy.registry import current
from combupy.schema import migrate


class Command(BaseCommand):
    help = "Bring the database up to date: combupy's core migrations, then the project's."

    def handle(self, args: argparse.Namespace, settings: Settings) -> int | None:
        applied = migrate(current())
        for migration in applied:
            print(f"Applied {migration.revision}: {migration.message}")
        if not applied:
            print("No migrations to apply.")
        return 0
