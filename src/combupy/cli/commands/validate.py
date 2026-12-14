"""`combupy validate [FOLDER...]`: check dataset folders offline, without a database.

The command prints `combupy.data_contract.validate_folder`'s findings, folder by folder: each
problem of reading the folder (`path:line: column: message`), each rule its facts break among
themselves (`folder: message`), a warning for each key the folder references but doesn't claim,
and a count of the facts, errors and warnings. It exits 1 if any folder has an error; warnings
alone exit 0. With no folder, it checks every dataset folder in DATA_DIR, and the ticker files
there (see `combupy.timeseries.ticker_files`): their problems, the entity dimensions' defaults that
the dataset folders claim as entities of another type, a warning for each default that none of
them claims, and a count of the tickers, errors and warnings, under DATA_DIR. Ticker files need
time series on.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from combupy.cli.base import BaseCommand, CommandError
from combupy.cli.output import shown_path
from combupy.cli.tickers import ticker_files
from combupy.conf import Settings
from combupy.data_contract import FolderValidation, dataset_folders, validate_folder
from combupy.facts import DesiredState

DATA_ERROR = 1


class Command(BaseCommand):
    help = (
        "Check dataset folders, and the ticker files, offline, without a database: their files,"
        " values, overlaps, lifetimes, hierarchy rules and codes."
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

    def handle(self, args: argparse.Namespace, settings: Settings) -> int | None:
        tickers = ticker_files(args.folders, settings)
        folders = args.folders or [
            shown_path(folder) for folder in dataset_folders(settings.DATA_DIR)
        ]
        if not folders and tickers is None:
            raise CommandError(
                "there is no dataset folder (a folder with a _dataset.tsv) in"
                f" {shown_path(settings.DATA_DIR)}: give the folders to validate, or set DATA_DIR"
            )
        validations = [validate_folder(folder) for folder in folders]
        for validation in validations:
            print_validation(validation)
        errors = sum(validation.errors for validation in validations)
        if tickers is not None:
            states = [v.reading.state for v in validations if v.reading.state is not None]
            errors += validate_tickers(tickers, states)
        return DATA_ERROR if errors else 0


def print_validation(validation: FolderValidation) -> None:
    """Print what validating a folder found, then the count of its facts, errors and warnings."""
    folder, state = validation.reading.folder, validation.reading.state
    for problem in validation.reading.problems:
        print(problem)
    for violation in validation.violations:
        print(f"{folder}: {violation.message}")
    dataset = folder.name if state is None else state.dataset.key
    for key in validation.unclaimed:
        print(
            f"{folder}: warning: {key}: {dataset} references it but doesn't claim it, so another"
            " dataset must claim it"
        )
    counts = [
        _count(0 if state is None else len(state.facts()), "fact"),
        _count(validation.errors, "error"),
        _count(len(validation.unclaimed), "warning"),
    ]
    print(f"{folder}: {', '.join(counts)}")


def validate_tickers(folder: Path, states: Sequence[DesiredState]) -> int:
    """Validate the ticker files in `folder`, the data folder, against the claims of the dataset
    folders' `states`, print what it found, and return how many errors it found."""
    from combupy.timeseries.ticker_files import validate_ticker_files  # Needs Pydantic.

    validation = validate_ticker_files(folder, states)
    for problem in (*validation.reading.problems, *validation.wrong_defaults):
        print(problem)
    for warning in validation.unclaimed:
        print(f"{warning.file}:{warning.line}: {warning.column}: warning: {warning.message}")
    counts = [
        _count(len(validation.reading.state.tickers), "ticker"),
        _count(validation.errors, "error"),
        _count(len(validation.unclaimed), "warning"),
    ]
    print(f"{folder}: {', '.join(counts)}")
    return validation.errors


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"
