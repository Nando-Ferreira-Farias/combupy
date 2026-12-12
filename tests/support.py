from __future__ import annotations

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
