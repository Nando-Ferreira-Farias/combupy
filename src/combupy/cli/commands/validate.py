"""`combupy validate [FOLDER...]`: check dataset folders offline, without a database."""

from __future__ import annotations

import argparse
from pathlib import Path

from combupy.cli.base import BaseCommand, CommandError
from combupy.conf import Settings
from combupy.data_contract import dataset_folders, validate_folder

DATA_ERROR = 1


class Command(BaseCommand):
    help = "Check dataset folders offline, without a database."

    def add_arguments(self, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("folders", metavar="FOLDER", nargs="*", type=Path)

    def handle(self, args: argparse.Namespace, settings: Settings) -> int | None:
        folders = args.folders or [_shown(folder) for folder in dataset_folders(settings.DATA_DIR)]
        if not folders:
            raise CommandError(
                "there is no dataset folder (a folder with a _dataset.tsv) in"
                f" {_shown(settings.DATA_DIR)}: give the folders to validate, or set DATA_DIR"
            )
        failed = False
        for folder in folders:
            validation = validate_folder(folder)
            state = validation.reading.state
            for problem in validation.reading.problems:
                print(problem)
            for violation in validation.violations:
                print(f"{folder}: {violation.message}")
            for key in validation.unclaimed:
                assert state is not None
                dataset = state.dataset.key
                print(
                    f"{folder}: warning: {key}: {dataset} references it but doesn't claim it, so"
                    " another dataset must claim it"
                )
            facts = 0 if state is None else len(state.facts())
            counts = [
                _count(facts, "fact"),
                _count(validation.errors, "error"),
                _count(len(validation.unclaimed), "warning"),
            ]
            print(f"{folder}: {', '.join(counts)}")
            failed = failed or validation.errors > 0
        return DATA_ERROR if failed else 0


def _shown(path: Path) -> Path:
    """`path` as the command shows it: from the working directory, when it lies within it."""
    try:
        return path.relative_to(Path.cwd())
    except ValueError:
        return path


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"
