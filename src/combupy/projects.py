"""Starting a combupy project: writing the project template into a new directory."""

from __future__ import annotations

import keyword
import re
from collections.abc import Mapping
from importlib.metadata import version
from importlib.util import find_spec
from pathlib import Path

from combupy.skills import install_skills

TEMPLATE = Path(__file__).parent / "project_template"
"""The files `start_project` writes, as they sit in the project.

A path component named `project_name` takes the project's name, a `-tpl` suffix is dropped, and
each `{{ placeholder }}` in a file is filled in. To add a file to new projects, add it here.
"""

PLACEHOLDER = re.compile(r"\{\{ (\w+) \}\}")


class ProjectError(Exception):
    """A project can't be started as asked."""


def start_project(name: str, directory: Path | None = None) -> Path:
    """Write a new project named `name` into `directory` (default: `./<name>`) and return it.

    The name is also the project's package's name, so it must be a valid package name that no
    other module has. The directory must be empty or not exist yet. combupy's agent skills go
    into the project's `.claude/skills/`.
    """
    problem = name_problem(name)
    if problem:
        raise ProjectError(f"{name!r} cannot name a project: {problem}")
    root = Path(name) if directory is None else directory
    if root.exists() and not root.is_dir():
        raise ProjectError(f"{root} is not a directory")
    if root.exists() and any(root.iterdir()):
        raise ProjectError(f"the directory {root} is not empty")
    write_template(root, {"project_name": name, "combupy_version": version("combupy")})
    install_skills(root / ".claude" / "skills")
    return root


def name_problem(name: str) -> str | None:
    if not name.isidentifier() or keyword.iskeyword(name):
        return "it must be a valid Python package name"
    if find_spec(name) is not None:
        return "it is the name of an existing Python module"
    return None


def write_template(root: Path, context: Mapping[str, str]) -> None:
    for source in sorted(TEMPLATE.rglob("*")):
        if not source.is_file():
            continue
        parts = [
            context["project_name"] if part == "project_name" else part
            for part in source.relative_to(TEMPLATE).parts
        ]
        target = root.joinpath(*parts)
        target = target.with_name(target.name.removesuffix("-tpl"))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(PLACEHOLDER.sub(lambda match: context[match[1]], source.read_text()))
