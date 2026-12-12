"""The `combupy` entry point: the command registry, argument parsing and exit codes."""

from __future__ import annotations

import argparse
import importlib
import pkgutil
import sys
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from combupy.catalog import CatalogError
from combupy.cli import commands as builtin_commands
from combupy.cli.base import USAGE_ERROR, BaseCommand, CommandError
from combupy.conf import Settings, SettingsError, load_settings
from combupy.registry import setup


def main(argv: Sequence[str] | None = None) -> int:
    """Run `combupy` with the given arguments and return its exit code.

    Exit codes: 0 for success, 1 for data or rule errors, 2 for usage errors (bad arguments,
    missing or invalid settings, or catalog mistakes).
    """
    try:
        return run(argv)
    except (SettingsError, CatalogError) as error:
        print(f"combupy: error: {error}", file=sys.stderr)
        return USAGE_ERROR
    except CommandError as error:
        print(f"combupy: error: {error}", file=sys.stderr)
        return error.exit_code
    except SystemExit as exit_:  # argparse exits after printing help or a usage error.
        return exit_code(exit_)


def run(argv: Sequence[str] | None) -> int:
    options, rest = settings_option_parser(allow_abbrev=False).parse_known_args(argv)
    builtins = builtin_command_modules()
    settings_free = {
        command_name(module) for module in builtins if not module.Command.requires_settings
    }
    # The command's name comes first among the arguments --settings leaves, as `combupy` has no
    # other option that takes a value.
    if rest and rest[0] in settings_free:
        settings = Settings(Path.cwd(), {})
        parser = build_parser(builtins)
    else:
        settings = load_settings(vars(options).get("settings"))
        parser = build_parser([*builtins, *settings.import_commands()])
    args = parser.parse_args(argv)
    command: BaseCommand = args.command
    if command.requires_models:
        setup(settings)
    return command.handle(args, settings) or 0


def builtin_command_modules() -> list[ModuleType]:
    """Every public module in `combupy.cli.commands` is a built-in command."""
    return [
        importlib.import_module(f"{builtin_commands.__name__}.{info.name}")
        for info in pkgutil.iter_modules(builtin_commands.__path__)
        if not info.name.startswith("_")
    ]


def settings_option_parser(*, allow_abbrev: bool = True) -> argparse.ArgumentParser:
    """A parser for the option every command accepts: `--settings`.

    `main` reads it before the other arguments, with no abbreviations, because the project's
    commands come from the settings and their own options are unknown yet.
    """
    parser = argparse.ArgumentParser(prog="combupy", add_help=False, allow_abbrev=allow_abbrev)
    parser.add_argument(
        "--settings",
        metavar="MODULE",
        default=argparse.SUPPRESS,
        help="the settings module, e.g. myproject.settings (default: COMBUPY_SETTINGS_MODULE,"
        " else settings_module in [tool.combupy])",
    )
    return parser


def build_parser(command_modules: Sequence[ModuleType]) -> argparse.ArgumentParser:
    """The `combupy` parser, with a subcommand per command module.

    A command's name is its module's last component. When two modules share a name, the later
    one wins, so a project's command replaces the built-in command of its name.
    """
    commands = {command_name(module): module for module in command_modules}
    common = [settings_option_parser()]
    parser = argparse.ArgumentParser(prog="combupy", parents=common)
    subparsers = parser.add_subparsers(title="commands", metavar="<command>", required=True)
    for name, module in sorted(commands.items()):
        command_class: type[BaseCommand] = module.Command
        command = command_class()
        subparser = subparsers.add_parser(
            name, help=command.help, description=command.help, parents=common
        )
        command.add_arguments(subparser)
        subparser.set_defaults(command=command)
    return parser


def command_name(module: ModuleType) -> str:
    return module.__name__.rpartition(".")[2]


def exit_code(exit_: SystemExit) -> int:
    if exit_.code is None:
        return 0
    if isinstance(exit_.code, int):
        return exit_.code
    return 1
