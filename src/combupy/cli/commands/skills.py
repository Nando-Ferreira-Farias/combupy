"""`combupy skills install [--target DIR] [--force]`: copy combupy's agent skills into a project.

The skills go into `.claude/skills/` in the project's root (the folder whose `pyproject.toml` has
a `[tool.combupy]` table, else the current folder), or into `--target`. The command prints a line
per skill. A skill you have edited is left as it is, with an error line and exit 1, unless
`--force` replaces it; a skill an older combupy installed, unedited, is updated.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from combupy.cli.app import settings_option_parser
from combupy.cli.base import BaseCommand
from combupy.cli.output import shown_path
from combupy.conf import Settings, find_project
from combupy.skills import Outcome, SkillInstall, install_skills

KEPT = 1
"""The exit code when a skill you edited is left as it is."""


class Command(BaseCommand):
    help = "Install combupy's agent skills into the project, for coding agents to read."
    requires_models = False
    requires_settings = False

    def add_arguments(self, parser: argparse.ArgumentParser) -> None:
        actions = parser.add_subparsers(title="actions", metavar="<action>", required=True)
        install = actions.add_parser(
            "install",
            help="copy the skills into the project",
            description=(
                "Copy combupy's agent skills into the project. A skill you have edited is left as"
                " it is, unless --force replaces it; one an older combupy installed is updated."
            ),
            parents=[settings_option_parser()],
        )
        install.add_argument(
            "--target",
            metavar="DIR",
            type=Path,
            help="the folder to copy the skills into (default: .claude/skills in the project)",
        )
        install.add_argument(
            "--force", action="store_true", help="replace the skills you have edited, too"
        )

    def handle(self, args: argparse.Namespace, settings: Settings) -> int | None:
        target = args.target or find_project()[0] / ".claude" / "skills"
        installs = install_skills(target, force=args.force)
        for install in installs:
            print_install(install)
        return KEPT if any(install.outcome is Outcome.KEPT for install in installs) else 0


def print_install(install: SkillInstall) -> None:
    """Print what installing a skill did: an error line on stderr if it was left as it is."""
    name, path = install.name, shown_path(install.path)
    match install.outcome:
        case Outcome.KEPT:
            print(
                f"combupy: error: {path} has been edited, so it is left as it is:"
                " pass --force to replace it",
                file=sys.stderr,
            )
        case Outcome.UP_TO_DATE:
            print(f"The {name} skill in {path} is up to date.")
        case Outcome.INSTALLED | Outcome.UPDATED | Outcome.REPLACED:
            print(f"{install.outcome.value.capitalize()} the {name} skill in {path}.")
