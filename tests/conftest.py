from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.support import Project


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Project]:
    """Run the test from an empty project directory, isolated from the host's configuration.

    Settings modules and command modules that a test writes are imported by combupy, so the
    modules and import path entries they add are removed afterwards.
    """
    for name in list(os.environ):
        if name.startswith("COMBUPY_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("NO_COLOR", "1")  # Python 3.14's argparse colours help when forced to.
    monkeypatch.chdir(tmp_path)
    saved_path = list(sys.path)
    saved_modules = set(sys.modules)
    yield Project(tmp_path)
    sys.path[:] = saved_path
    for name in set(sys.modules) - saved_modules:
        del sys.modules[name]
