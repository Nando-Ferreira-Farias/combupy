"""combupy's extras, such as `combupy[api]`: whether the packages one installs are, and what to say
when some are missing.

A part of combupy that needs an extra's packages checks them before it uses them, and says which
are missing and which extra installs them::

    if missing := missing_packages({"starlette": "Starlette", "pydantic": "Pydantic"}):
        raise SettingsError(needs("the web application", missing, "combupy[api]"))
"""

from __future__ import annotations

import importlib
from collections.abc import Mapping, Sequence

from combupy.text import listed


def missing_packages(packages: Mapping[str, str]) -> list[str]:
    """The names of the `packages` that can't be imported: `packages` gives each package's name
    by the module it is imported by, such as `{"pyarrow": "pyarrow"}`."""
    return [name for module, name in packages.items() if not _importable(module)]


def needs(what: str, missing: Sequence[str], extra: str) -> str:
    """The problem of `what` needing the `missing` packages, by their names, which `extra`
    installs: "the web application needs Starlette, which is missing: install combupy[api]"."""
    which = "which is" if len(missing) == 1 else "which are"
    return f"{what} needs {listed(missing)}, {which} missing: install {extra}"


def _importable(module: str) -> bool:
    try:
        importlib.import_module(module)
    except ImportError:
        return False
    return True
