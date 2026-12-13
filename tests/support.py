from __future__ import annotations

import sys
import textwrap
from pathlib import Path

import pytest
import sqlalchemy as sa

from combupy.cli import main
from combupy.registry import Registry


class Project:
    """A temporary project directory that tests write files into and run combupy from."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def write(self, relative_path: str, content: str) -> Path:
        path = self.root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(content).lstrip())
        return path

    def forget_modules(self) -> None:
        """Remove the project's modules from `sys.modules`, so that the next import of a module
        the test has rewritten reads the new file, as a new `combupy` process would."""
        for name, module in list(sys.modules.items()):
            files = [getattr(module, "__file__", None), *getattr(module, "__path__", [])]
            if any(file and Path(file).is_relative_to(self.root) for file in files):
                del sys.modules[name]


class Folder:
    """A dataset folder that a test writes TSV files into. In the rows a test writes, `|`
    separates the cells (a TAB in the file)."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def write(self, relative_path: str, *rows: str) -> Path:
        path = self.root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(row.replace("|", "\t") + "\n" for row in rows))
        return path


def run(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    """Run `combupy` with the arguments `argv`, in process, and return its exit code and what it
    prints to the standard output and to the standard error."""
    capsys.readouterr()
    exit_code = main(argv)
    captured = capsys.readouterr()
    return exit_code, captured.out, captured.err


def copy_rows_without_combupy(registry: Registry, table: str) -> None:
    """Insert a copy of every row of the registry's table `table` straight into the database, as
    a writer that bypasses combupy would. Each copy overlaps its original version."""
    schema = registry.settings.REGISTRY_SCHEMA
    copy = f'INSERT INTO "{schema}"."{table}" SELECT * FROM "{schema}"."{table}"'
    with registry.engine.begin() as connection:
        connection.execute(sa.text(copy))
