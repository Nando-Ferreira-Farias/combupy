"""Following the documentation's runnable pages (the tutorial and the how-to guides) step by step,
as a reader would, so that every step on them works as written.

A `Reader` follows pages in order, in a working folder of its own, with this checkout's combupy.
Each code block of a page is a step, run in the order of the page:

- A `console` block holds commands, each on a line that starts with `$ `, and what each prints
  (its standard output and error) on the lines after it. What it prints must match what the page
  shows, where `...` matches anything, as in doctests. A command must succeed, unless what the
  page shows of it is an error (`combupy: error: ...`). `cd DIR` and `export NAME=VALUE` change
  the folder and the environment of the later commands. Every other command runs as a process
  (not through a shell), with this Python environment's scripts first on the PATH, so that
  `combupy` and `python` are this checkout's.
- A `pycon` block is part of a Python session started in the working folder. The session's
  examples run as doctests: what each prints must match what the page shows. A run of `pycon`
  blocks with only prose between them is one session.
- A `{code-block}` whose `:caption:` names a file writes the file, with the block as its whole
  content. When the file exists, the block must show what changes: it emphasizes every line it
  changes or adds (`:emphasize-lines:`), and removes none. A caption
  ``At the start of `f()` in `path` `` or ``At the end of `f()` in `path` `` adds the block's
  lines there in the function `f` of an existing Python file, such as a generated migration. That
  path may hold `*`, which must match one file.

Any other code block fails the page: a runnable page shows nothing that the reader can't run.

The reader stands in for the reader's setup in one way: `export COMBUPY_DATABASE_URL=...` gives
the test's database, whatever URL the page shows.
"""

from __future__ import annotations

import ast
import difflib
import doctest
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from markdown_it import MarkdownIt

SCRIPTS = Path(sys.executable).parent
"""This Python environment's scripts, `combupy` and `python` among them."""

DATABASE_URL = "COMBUPY_DATABASE_URL"
ERROR = "combupy: error: "
"""What a command's output shows when it fails, as the page shows it."""


class StepFailed(AssertionError):
    """A step of a page doesn't work as the page says."""


EDIT = re.compile(r"At the (?P<where>start|end) of `(?P<function>\w+)\(\)` in `(?P<path>[^`]+)`")
"""A caption that adds a block's lines to a function of a file."""


def function_lines(path: Path, name: str) -> tuple[int, int]:
    """Where lines go at the start and at the end of the body of the function `name` in the
    Python file `path`, as indexes of its lines: before its first statement after a docstring,
    and after its last statement."""
    function = next(
        node
        for node in ast.parse(path.read_text()).body
        if isinstance(node, ast.FunctionDef) and node.name == name
    )
    body = function.body
    docstring = isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
    first = body[1] if docstring and len(body) > 1 else body[0]
    return first.lineno - 1, body[-1].end_lineno or body[-1].lineno


def line_numbers(ranges: str) -> set[int]:
    """The line numbers of `:emphasize-lines:`, such as `3,5-7`."""
    numbers: set[int] = set()
    for part in filter(None, (part.strip() for part in ranges.split(","))):
        first, _, last = part.partition("-")
        numbers.update(range(int(first), int(last or first) + 1))
    return numbers


@dataclass(frozen=True)
class Block:
    """A code block of a page."""

    page: Path
    line: int
    """The line of the page where the block's content starts, from 1."""
    language: str
    options: dict[str, str]
    content: str

    def where(self) -> str:
        return f"{self.page}:{self.line}"


def blocks(page: Path) -> list[Block]:
    """The code blocks of a MyST page, in order, with a directive's options apart."""
    found = []
    for token in MarkdownIt("commonmark").parse(page.read_text()):
        if token.type != "fence" or token.map is None:
            continue
        info = token.info.strip()
        language = info
        lines = token.content.splitlines(keepends=True)
        options: dict[str, str] = {}
        if info.startswith("{"):
            directive, _, argument = info.partition("}")
            language = f"{directive}}} {argument.strip()}".strip()
            while lines and lines[0].startswith(":"):
                name, _, value = lines.pop(0)[1:].partition(":")
                options[name.strip()] = value.strip()
            if lines and not lines[0].strip():
                lines.pop(0)
        start = token.map[1] - len(lines) - 1
        found.append(Block(page, start + 1, language, options, "".join(lines)))
    return found


def toctree(index: Path) -> list[Path]:
    """The pages that the `{toctree}` of the page `index` lists, in its order."""
    return [
        index.parent / f"{line.strip()}.md"
        for block in blocks(index)
        if block.language == "{toctree}"
        for line in block.content.splitlines()
        if line.strip()
    ]


def base_environment() -> dict[str, str]:
    """The environment of a reader's commands: this one, without combupy's settings, with this
    Python environment's scripts first on the PATH."""
    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("COMBUPY_") and name != "PYTHONPATH"
    }
    environment.update(
        PATH=f"{SCRIPTS}{os.pathsep}{environment.get('PATH', '')}",
        NO_COLOR="1",
        PYTHONIOENCODING="utf-8",
        PYTHONUNBUFFERED="1",
        COLUMNS="80",
    )
    return environment


@dataclass
class Reader:
    """Follows runnable pages, from the folder `root`."""

    root: Path
    database_url: str
    """The URL that `export COMBUPY_DATABASE_URL=...` gives."""
    cwd: Path = field(init=False)
    environment: dict[str, str] = field(default_factory=base_environment)
    commands: list[str] = field(default_factory=list)
    """The commands run so far, as the pages write them, and `python` for each Python session."""

    def __post_init__(self) -> None:
        self.cwd = self.root

    def copy(self, root: Path, database_url: str) -> Reader:
        """A reader who has followed the same pages, in a copy of this reader's folder at `root`,
        with the database at `database_url`, a copy of this reader's."""
        shutil.copytree(self.root, root, symlinks=True)
        copy = Reader(root, database_url, environment=dict(self.environment))
        copy.cwd = root / self.cwd.relative_to(self.root)
        if DATABASE_URL in copy.environment:
            copy.environment[DATABASE_URL] = database_url
        return copy

    def follow(self, page: Path) -> None:
        """Run every step of `page`. Raises `StepFailed` at the first step that fails."""
        session: list[Block] = []
        for block in blocks(page):
            if block.language == "pycon":
                session.append(block)
                continue
            self.python(page, session)
            session = []
            if block.language == "console":
                self.console(block)
            elif block.language.startswith("{code-block}") and "caption" in block.options:
                self.write(block)
            else:
                raise StepFailed(f"{block.where()}: a {block.language!r} block can't be run")
        self.python(page, session)

    def python(self, page: Path, session: list[Block]) -> None:
        """Run a Python session, whose examples are the `pycon` blocks of `session`, as doctests.

        The doctests' file has the session's lines where the page has them, so that a failure
        gives the page's line.
        """
        if not session:
            return
        self.commands.append("python")
        lines = [""] * (session[-1].line + session[-1].content.count("\n"))
        for block in session:
            for number, line in enumerate(block.content.splitlines(), start=block.line):
                lines[number - 1] = line
        with tempfile.TemporaryDirectory() as folder:
            doctests = Path(folder) / page.name
            doctests.write_text("\n".join(lines) + "\n")
            command = ["python", "-m", "doctest", "-o", "ELLIPSIS", str(doctests)]
            result = self.process(command)
        if result.returncode != 0:
            output = result.stdout.replace(str(doctests), str(page))
            raise StepFailed(f"{session[0].where()}: the Python session fails:\n{output}")

    def console(self, block: Block) -> None:
        steps: list[tuple[str, list[str]]] = []
        for line in block.content.splitlines():
            if line.startswith("$ "):
                steps.append((line[2:], []))
            elif steps:
                steps[-1][1].append(line)
            else:
                raise StepFailed(f"{block.where()}: output before any command: {line!r}")
        for command, shown in steps:
            self.run(block, command, shown)

    def run(self, block: Block, command: str, shown: list[str]) -> None:
        self.commands.append(command)
        words = shlex.split(command)
        if words[0] == "cd":
            self.cwd = (self.cwd / words[1]).resolve()
            return
        if words[0] == "export":
            name, _, value = words[1].partition("=")
            self.environment[name] = self.database_url if name == DATABASE_URL else value
            return
        result = self.process(words)
        expected = "".join(f"{line}\n" for line in shown)
        if not doctest.OutputChecker().check_output(expected, result.stdout, doctest.ELLIPSIS):
            raise StepFailed(
                f"{block.where()}: `{command}` printed:\n{result.stdout}\nbut the page shows:\n"
                f"{expected}"
            )
        if result.returncode != 0 and ERROR not in expected:
            raise StepFailed(f"{block.where()}: `{command}` exited with {result.returncode}")

    def write(self, block: Block) -> None:
        """Write the file that the block's caption names, or add the block to it."""
        caption = block.options["caption"]
        if edit := EDIT.fullmatch(caption):
            path = self.existing(block, edit["path"])
            lines = path.read_text().splitlines(keepends=True)
            at = function_lines(path, edit["function"])[0 if edit["where"] == "start" else 1]
            path.write_text("".join([*lines[:at], block.content, *lines[at:]]))
            return
        path = self.cwd / caption.strip("`")
        if path.exists():
            self.check_changes(block, path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(block.content)

    def check_changes(self, block: Block, path: Path) -> None:
        """Check that a block that writes `path` again emphasizes every line it changes or adds,
        and removes none, so that the page shows what changes."""
        emphasized = line_numbers(block.options.get("emphasize-lines", ""))
        old = path.read_text().splitlines()
        new = block.content.splitlines()
        matcher = difflib.SequenceMatcher(a=old, b=new, autojunk=False)
        for tag, old_start, old_end, start, end in matcher.get_opcodes():
            count = (old_end - old_start) - (end - start)
            if tag != "equal" and count > 0:
                raise StepFailed(
                    f"{block.where()}: {path.name} removes {count} line{'s' * (count > 1)}"
                    f" (from line {old_start + 1} of the file), which the page can't show"
                )
            for number in range(start + 1, end + 1):
                if tag != "equal" and number not in emphasized:
                    raise StepFailed(
                        f"{block.where()}: {path.name} changes line {number} without emphasizing"
                        " it (:emphasize-lines:)"
                    )

    def existing(self, block: Block, pattern: str) -> Path:
        """The one file in the working folder that `pattern` names."""
        found = sorted(self.cwd.glob(pattern))
        if len(found) != 1:
            raise StepFailed(f"{block.where()}: {pattern} matches {len(found)} files")
        return found[0]

    def process(self, command: list[str]) -> subprocess.CompletedProcess[str]:
        """Run `command` in the working folder, with what it prints to stdout and stderr as one
        output."""
        return subprocess.run(
            command,
            cwd=self.cwd,
            env=self.environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            timeout=300,
            check=False,
        )
