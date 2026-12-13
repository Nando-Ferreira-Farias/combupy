"""`combupy validate [FOLDER...]`: check dataset folders offline, without a database."""

from __future__ import annotations

import argparse
from pathlib import Path

from combupy.cli.base import BaseCommand
from combupy.conf import Settings
from combupy.data_contract import validate_folder

DATA_ERROR = 1


class Command(BaseCommand):
    help = "Check dataset folders offline, without a database."

    def add_arguments(self, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("folders", metavar="FOLDER", nargs="*", type=Path)

    def handle(self, args: argparse.Namespace, settings: Settings) -> int | None:
        failed = False
        for folder in args.folders:
            validation = validate_folder(folder)
            state = validation.reading.state
            facts = 0 if state is None else len(state.facts())
            print(f"{folder}: {facts} facts, {validation.errors} errors, 0 warnings")
            failed = failed or validation.errors > 0
        return DATA_ERROR if failed else 0
