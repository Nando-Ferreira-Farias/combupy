"""`combupy startproject NAME [DIRECTORY]`: create a combupy project."""

from __future__ import annotations

import argparse
from pathlib import Path

from combupy.cli.base import BaseCommand, CommandError
from combupy.conf import Settings
from combupy.projects import ProjectError, start_project


class Command(BaseCommand):
    help = (
        "Create a project: a settings module, a models package, the server files (urls.py, asgi.py"
        " and wsgi.py), migrations and data folders, and combupy's agent skills."
    )
    requires_models = False
    requires_settings = False

    def add_arguments(self, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("name", help="the project's name, which is also its package's name")
        parser.add_argument(
            "directory",
            nargs="?",
            type=Path,
            help="the directory to write the project into (default: ./NAME)",
        )

    def handle(self, args: argparse.Namespace, settings: Settings) -> int | None:
        try:
            root = start_project(args.name, args.directory)
        except ProjectError as error:
            raise CommandError(str(error)) from None
        print(f"Created the {args.name} project in {root}.")
        return 0
