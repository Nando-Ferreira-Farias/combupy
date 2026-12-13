from __future__ import annotations

import re

import pytest

from combupy.cli import main
from tests.support import Project


@pytest.fixture
def greet_project(project: Project) -> Project:
    """A project whose settings module registers a `greet` command."""
    project.write(
        "pyproject.toml",
        """
        [tool.combupy]
        settings_module = "demo.settings"
        """,
    )
    project.write("demo/__init__.py", "")
    project.write("demo/settings.py", 'COMMANDS = ["demo.commands.greet"]\n')
    project.write("demo/commands/__init__.py", "")
    project.write(
        "demo/commands/greet.py",
        """
        from combupy.cli import BaseCommand


        class Command(BaseCommand):
            help = "Greet someone."

            def add_arguments(self, parser):
                parser.add_argument("who")

            def handle(self, args, settings):
                print(f"Hello, {args.who}!")
        """,
    )
    return project


def commands_listed(help_text: str) -> list[str]:
    """The command names in the commands section of `combupy --help`."""
    section = help_text.split("\ncommands:\n", 1)[1]
    return re.findall(r"^    (\S+)", section, flags=re.MULTILINE)


def test_help_lists_the_built_in_commands(
    project: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["--help"])

    assert exit_code == 0
    assert "help" in commands_listed(capsys.readouterr().out)


def test_help_lists_a_command_registered_in_settings_with_the_built_in_ones(
    greet_project: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["--help"])

    assert exit_code == 0
    assert {"greet", "help"} <= set(commands_listed(capsys.readouterr().out))


def test_a_command_registered_in_settings_runs(
    greet_project: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["greet", "world"])

    assert exit_code == 0
    assert capsys.readouterr().out == "Hello, world!\n"


def test_a_command_registered_in_settings_replaces_the_built_in_command_of_its_name(
    greet_project: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    greet_project.write("demo/settings.py", 'COMMANDS = ["demo.commands.help"]\n')
    greet_project.write(
        "demo/commands/help.py",
        """
        from combupy.cli import BaseCommand


        class Command(BaseCommand):
            help = "Point to the project's handbook."

            def handle(self, args, settings):
                print("See HANDBOOK.md")
        """,
    )

    exit_code = main(["help"])

    assert exit_code == 0
    assert capsys.readouterr().out == "See HANDBOOK.md\n"


def test_the_help_command_explains_one_command(
    greet_project: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["help", "greet"])

    assert exit_code == 0
    assert capsys.readouterr().out.startswith("usage: combupy greet [-h] [--settings MODULE] who\n")


def test_the_help_command_lists_the_commands_of_the_chosen_settings_module(
    greet_project: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    greet_project.write("demo/staging.py", 'COMMANDS = ["demo.commands.wave"]\n')
    greet_project.write(
        "demo/commands/wave.py",
        """
        from combupy.cli import BaseCommand


        class Command(BaseCommand):
            help = "Wave."
        """,
    )

    exit_code = main(["help", "--settings", "demo.staging"])

    assert exit_code == 0
    listed = commands_listed(capsys.readouterr().out)
    assert "wave" in listed
    assert "greet" not in listed


def test_an_unknown_time_zone_is_a_usage_error(
    greet_project: Project, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("COMBUPY_TIME_ZONE", "Mars/Olympus_Mons")

    exit_code = main(["greet", "world"])

    assert exit_code == 2
    assert capsys.readouterr().err == (
        "combupy: error: TIME_ZONE (from COMBUPY_TIME_ZONE):"
        " 'Mars/Olympus_Mons' is not a known time zone\n"
    )


def test_an_unimportable_settings_module_is_a_usage_error(
    greet_project: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["greet", "world", "--settings", "demo.production"])

    assert exit_code == 2
    assert capsys.readouterr().err == (
        "combupy: error: cannot import the settings module 'demo.production'"
        " (No module named 'demo.production')\n"
    )


def test_an_unimportable_models_module_is_a_usage_error(
    greet_project: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    greet_project.write(
        "demo/settings.py",
        """
        COMMANDS = ["demo.commands.greet"]
        MODELS = ["demo.models"]
        """,
    )

    exit_code = main(["greet", "world"])

    assert exit_code == 2
    assert capsys.readouterr().err == (
        "combupy: error: MODELS (from demo.settings):"
        " cannot import 'demo.models' (No module named 'demo.models')\n"
    )


def test_a_missing_database_url_is_a_usage_error(
    greet_project: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    greet_project.write("demo/settings.py", 'COMMANDS = ["demo.commands.database"]\n')
    greet_project.write(
        "demo/commands/database.py",
        """
        from combupy.cli import BaseCommand


        class Command(BaseCommand):
            help = "Print the database URL."

            def handle(self, args, settings):
                print(settings.DATABASE_URL)
        """,
    )

    exit_code = main(["database"])

    assert exit_code == 2
    assert capsys.readouterr().err == (
        "combupy: error: DATABASE_URL is not set. Set the COMBUPY_DATABASE_URL environment"
        " variable, DATABASE_URL in the settings module or database_url in [tool.combupy].\n"
    )


@pytest.mark.parametrize(
    "argv",
    [
        ["time_zone", "--settings", "demo.staging"],
        ["--settings", "demo.staging", "time_zone"],
        ["time_zone", "--settings=demo.staging"],
    ],
)
def test_the_settings_option_chooses_the_settings_module(
    greet_project: Project, capsys: pytest.CaptureFixture[str], argv: list[str]
) -> None:
    greet_project.write(
        "demo/staging.py",
        """
        COMMANDS = ["demo.commands.time_zone"]
        TIME_ZONE = "America/Santiago"
        """,
    )
    greet_project.write(
        "demo/commands/time_zone.py",
        """
        from combupy.cli import BaseCommand


        class Command(BaseCommand):
            help = "Print the time zone."

            def handle(self, args, settings):
                print(settings.TIME_ZONE)
        """,
    )

    exit_code = main(argv)

    assert exit_code == 0
    assert capsys.readouterr().out == "America/Santiago\n"


def test_a_command_option_that_abbreviates_settings_stays_the_commands(
    greet_project: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    greet_project.write("demo/settings.py", 'COMMANDS = ["demo.commands.configure"]\n')
    greet_project.write(
        "demo/commands/configure.py",
        """
        from combupy.cli import BaseCommand


        class Command(BaseCommand):
            help = "Set a value."

            def add_arguments(self, parser):
                parser.add_argument("--set")

            def handle(self, args, settings):
                print(args.set)
        """,
    )

    exit_code = main(["configure", "--set", "colour=blue"])

    assert exit_code == 0
    assert capsys.readouterr().out == "colour=blue\n"


def test_the_settings_option_needs_a_module_name(
    project: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["help", "--settings"])

    assert exit_code == 2
    assert capsys.readouterr().err.endswith(
        "combupy: error: argument --settings: expected one argument\n"
    )
