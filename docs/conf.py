"""Sphinx configuration for combupy's documentation site.

One build is one docs version: `dev` from main, or a release such as `0.1.0`. The build reads its
docs version from the `DOCS_VERSION` environment variable (default `dev`), and is published into
the site folder of that name (see `scripts/publish_docs.py`).
"""

from __future__ import annotations

import builtins
import os
import sys
import tomllib
from importlib.metadata import version as installed_version
from pathlib import Path

from docutils import nodes
from pydantic import BaseModel
from sphinx import addnodes
from sphinx.application import Sphinx

sys.path.insert(0, str(Path(__file__).parent / "_ext"))

ROOT = Path(__file__).resolve().parents[1]
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text())

SITE_URL: str = PYPROJECT["project"]["urls"]["Documentation"]
"""Where the site is served. Each docs version is a folder under it."""
DOCS_VERSION = os.environ.get("DOCS_VERSION", "dev")

project = "combupy"
author = "Nando Farias"
copyright = "Nando Farias"
release = installed_version("combupy")
version = release

extensions = [
    "myst_parser",
    "sphinx.ext.autodoc",
    "llms_txt",  # In _ext.
    "combupy_reference",  # In _ext.
    "query_model_reference",  # In _ext.
    "http_reference",  # In _ext.
]
exclude_patterns = [
    "_build",
    # Written for the maintainers and their agents, not published.
    "adr",
    "agents",
]

# Docstrings mark names with single backquotes, as Markdown does: read them as Python objects,
# which become links where autodoc documents them.
default_role = "py:obj"
autodoc_member_order = "bysource"

html_theme = "pydata_sphinx_theme"
html_title = "combupy"
html_baseurl = f"{SITE_URL}{DOCS_VERSION}/"
html_theme_options = {
    "navbar_start": ["navbar-logo", "version-switcher"],
    "switcher": {
        # Every docs version reads the one switcher.json at the site root, so that old versions
        # list the releases that came after them.
        "json_url": f"{SITE_URL}switcher.json",
        "version_match": DOCS_VERSION,
    },
    # The switcher file is written when a build is published, so a build can't check it.
    "check_switcher": False,
    # Warns readers of any version but the one the switcher marks `"preferred": true`.
    "show_version_warning_banner": True,
}


def setup(app: Sphinx) -> None:
    app.connect("autodoc-skip-member", skip_model_config)
    app.connect("autodoc-process-signature", model_signature)
    app.connect("doctree-read", unlink_builtin_classes)


BUILTIN_CLASSES = frozenset(name for name, obj in vars(builtins).items() if isinstance(obj, type))


def unlink_builtin_classes(app: Sphinx, doctree: nodes.document) -> None:
    """Leave builtin classes in signatures, such as `type` in `type[BaseModel]`, as plain text.

    The site has no page for them, and Sphinx would otherwise link each to a documented attribute
    of its name, such as `Problem.type`.
    """
    for node in list(doctree.findall(addnodes.pending_xref)):
        if node.get("refdomain") == "py" and node.get("reftarget") in BUILTIN_CLASSES:
            node.replace_self(node.children)


def skip_model_config(
    app: Sphinx, what: str, name: str, obj: object, skip: bool, options: object
) -> bool | None:
    """Leave out a Pydantic model's configuration, which Pydantic's own docstring describes."""
    return True if name == "model_config" else None


def model_signature(
    app: Sphinx,
    what: str,
    name: str,
    obj: object,
    options: object,
    signature: str | None,
    return_annotation: str | None,
) -> tuple[str, str | None] | None:
    """Show a Pydantic model without its signature: its fields, each documented below it, are
    its keyword arguments, and their annotations hold Pydantic's validation."""
    if isinstance(obj, type) and issubclass(obj, BaseModel):
        return "", return_annotation
    return None
