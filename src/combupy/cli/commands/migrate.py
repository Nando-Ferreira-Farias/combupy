"""`combupy migrate`: apply combupy's core migrations, then the project's."""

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
