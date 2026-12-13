from __future__ import annotations

import sys
import textwrap
from pathlib import Path

import sqlalchemy as sa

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


def copy_rows_without_combupy(registry: Registry, table: str) -> None:
    """Insert a copy of every row of the registry's table `table` straight into the database, as
    a writer that bypasses combupy would. Each copy overlaps its original version."""
    schema = registry.settings.REGISTRY_SCHEMA
    copy = f'INSERT INTO "{schema}"."{table}" SELECT * FROM "{schema}"."{table}"'
    with registry.engine.begin() as connection:
        connection.execute(sa.text(copy))
