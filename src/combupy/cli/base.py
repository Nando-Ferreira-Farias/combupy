"""The base class of every combupy command, built-in or registered by a project."""

from __future__ import annotations

import argparse
from typing import ClassVar

from combupy.conf import Settings


class BaseCommand:
    """A `combupy` command.

    A command module defines a class named `Command` that subclasses `BaseCommand`. The command's
    name is the module's last component: `myproject.commands.load_prices` is `load_prices`.
    """

    help: ClassVar[str] = ""
    """One line describing the command, shown by `combupy --help`."""

    requires_models: ClassVar[bool] = True
    """Whether combupy imports the project's MODELS before the command runs."""

    def add_arguments(self, parser: argparse.ArgumentParser) -> None:
        """Add the command's own arguments to its parser."""

    def handle(self, args: argparse.Namespace, settings: Settings) -> int | None:
        """Run the command and return its exit code (None means 0)."""
        raise NotImplementedError
