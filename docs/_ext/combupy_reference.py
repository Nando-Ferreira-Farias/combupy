"""A Sphinx extension that generates the reference of combupy's commands and settings from the
code, so that the reference can't drift from it.

- `{combupy-commands}` writes a section for every built-in command, from the command registry:
  its module's docstring, then its `--help`, and the same for each of its subcommands. A section's
  id is `command-<name>`.
- `{combupy-settings}` writes a section for every setting, from the settings table
  (`combupy.conf.SETTINGS`): its `Settings` property's docstring, its default, the kind of value
  it takes, and where it can be written. A section's id is `setting-<name>`, in lower case with
  dashes.

Docstrings are read as MyST Markdown, as the pages are.
"""

from __future__ import annotations

import argparse
import inspect
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

from docutils import nodes
from sphinx.application import Sphinx
from sphinx.pycode import ModuleAnalyzer
from sphinx.util.docutils import SphinxDirective
from sphinx.util.typing import ExtensionMetadata

from combupy import conf
from combupy.cli.app import build_parser, builtin_command_modules, command_name

HELP_WIDTH = "90"
"""The width `--help` is formatted to, as on a terminal of this many columns."""


def setup(app: Sphinx) -> ExtensionMetadata:
    app.add_directive("combupy-commands", CommandsDirective)
    app.add_directive("combupy-settings", SettingsDirective)
    return {"version": "1", "parallel_read_safe": True, "parallel_write_safe": True}


class CommandsDirective(SphinxDirective):
    """A section for every built-in `combupy` command."""

    def run(self) -> list[nodes.Node]:
        modules = builtin_command_modules()
        self.note_sources(modules)
        parser = build_parser(modules)
        docs = {command_name(module): module.__doc__ or "" for module in modules}
        return [
            self.command_section(name, subparser, docs[name])
            for name, subparser in sorted(subcommands(parser).items())
        ]

    def command_section(
        self, name: str, parser: argparse.ArgumentParser, doc: str
    ) -> nodes.section:
        section = new_section(f"command-{name.replace(' ', '-')}", f"combupy {name}")
        if doc:
            section += self.parse_text_to_nodes(inspect.cleandoc(doc))
        section += nodes.literal_block(text=help_text(parser), language="text")
        for subname, subparser in sorted(subcommands(parser).items()):
            section += self.command_section(f"{name} {subname}", subparser, "")
        return section

    def note_sources(self, modules: list[ModuleType]) -> None:
        """Rebuild the page when a command's module changes."""
        for module in modules:
            if module.__file__:
                self.env.note_dependency(module.__file__)


class SettingsDirective(SphinxDirective):
    """A section for every setting, and one for the settings module that holds them."""

    def run(self) -> list[nodes.Node]:
        if conf.__file__:
            self.env.note_dependency(conf.__file__)
        sections = [self.setting_section(setting) for setting in conf.SETTINGS]
        return [*sections, self.settings_module_section()]

    def setting_section(self, setting: conf.Setting) -> nodes.section:
        name = setting.name
        section = new_section(setting_id(name), name)
        section += self.parse_text_to_nodes(docstring(getattr(conf.Settings, name)))
        env_format = "" if setting.from_env is str else f". {docstring(setting.from_env)}"
        fields = [
            ("Default", default_text(setting.default)),
            ("Value", docstring(setting.check)),
            ("Environment variable", f"`{conf.ENV_PREFIX}{name}`{env_format}"),
            ("Settings module", f"`{name}`"),
            ("`[tool.combupy]`", f"`{name.lower()}`"),
        ]
        section += self.parse_text_to_nodes(field_list(fields))
        return section

    def settings_module_section(self) -> nodes.section:
        name = conf.SETTINGS_MODULE
        section = new_section(setting_id(name), name)
        attribute_docs = ModuleAnalyzer.for_module(conf.__name__).find_attr_docs()
        section += self.parse_text_to_nodes(" ".join(attribute_docs["", name]))
        fields = [
            ("Default", "none: a project needs no settings module"),
            ("Value", docstring(conf.text)),
            ("Command line", "`--settings MODULE`, before or after the command's name"),
            ("Environment variable", f"`{conf.ENV_PREFIX}{name}`"),
            ("`[tool.combupy]`", f"`{name.lower()}`"),
        ]
        section += self.parse_text_to_nodes(field_list(fields))
        return section


def new_section(section_id: str, title: str) -> nodes.section:
    section = nodes.section(ids=[section_id])
    section += nodes.title("", "", nodes.literal(text=title))
    return section


def setting_id(name: str) -> str:
    return f"setting-{name.lower().replace('_', '-')}"


def subcommands(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    """The subcommands of a parser, by name."""
    found: dict[str, argparse.ArgumentParser] = {}
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            found.update(action.choices)
    return found


@contextmanager
def plain_terminal() -> Iterator[None]:
    """Format help as on a terminal of `HELP_WIDTH` columns, without colours."""
    variables = {"COLUMNS": HELP_WIDTH, "NO_COLOR": "1", "PYTHON_COLORS": "0"}
    saved = {name: os.environ.get(name) for name in variables}
    os.environ.update(variables)
    try:
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                del os.environ[name]
            else:
                os.environ[name] = value


def help_text(parser: argparse.ArgumentParser) -> str:
    """What `--help` prints for a command."""
    with plain_terminal():
        return parser.format_help().rstrip()


def docstring(value: Any) -> str:
    return inspect.cleandoc(value.__doc__ or "")


def default_text(value: object) -> str:
    if value is None:
        return "none"
    if isinstance(value, tuple):
        return f"`{list(value)!r}`"
    if isinstance(value, Path):
        return f"`{value}`"
    if isinstance(value, timedelta) and value == timedelta(days=value.days):
        return f"`{value.days} days`"  # As a project writes it.
    return f"`{value}`"


def field_list(fields: list[tuple[str, str]]) -> str:
    """Fields as a Markdown list, each with its name in bold."""
    return "\n".join(f"- **{name}:** {body}" for name, body in fields)
