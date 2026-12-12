"""The base class of every combupy command, built-in or registered by a project."""

from __future__ import annotations

import argparse
from typing import ClassVar

from combupy.conf import Settings

USAGE_ERROR = 2


class CommandError(Exception):
    """A command can't do what it was asked. `combupy` prints the message and exits with
    `exit_code` (default 2, a usage error)."""

    def __init__(self, message: str, exit_code: int = USAGE_ERROR) -> None:
        super().__init__(message)
        self.exit_code = exit_code


class BaseCommand:
    """A `combupy` command.

    A command module defines a class named `Command` that subclasses `BaseCommand`. The command's
    name is the module's last component: `myproject.commands.load_prices` is `load_prices`.
    """

    help: ClassVar[str] = ""
    """One line describing the command, shown by `combupy --help`."""

    requires_models: ClassVar[bool] = True
    """Whether combupy loads the project's models before the command runs.

    It imports the MODELS modules, checks the catalog and sets up the registry
    (`combupy.setup`), so a command that does gets the registry from `combupy.registry.current()`.
    """

    requires_settings: ClassVar[bool] = True
    """Whether the command needs the project's settings.

    A built-in command that doesn't, such as `startproject`, runs without reading them, so broken
    settings can't stop it: it gets the defaults. A project's command of the same name never runs.
    """

    def add_arguments(self, parser: argparse.ArgumentParser) -> None:
        """Add the command's own arguments to its parser."""

    def handle(self, args: argparse.Namespace, settings: Settings) -> int | None:
        """Run the command and return its exit code (None means 0).

        Raise `CommandError` to stop with a message.
        """
        raise NotImplementedError
