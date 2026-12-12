"""`combupy help [COMMAND]`: show the list of commands, or one command's help."""

from __future__ import annotations

import argparse

from combupy.cli.base import BaseCommand
from combupy.conf import Settings


class Command(BaseCommand):
    help = "Show the list of commands, or one command's help."
    requires_models = False

    def add_arguments(self, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("name", nargs="?", metavar="COMMAND", help="the command to explain")

    def handle(self, args: argparse.Namespace, settings: Settings) -> int | None:
        from combupy.cli.app import main

        settings_option = ["--settings", args.settings] if "settings" in args else []
        command = [args.name] if args.name else []
        return main([*settings_option, *command, "--help"])
