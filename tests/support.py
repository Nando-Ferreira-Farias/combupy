from __future__ import annotations

import sys
import textwrap
from pathlib import Path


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
