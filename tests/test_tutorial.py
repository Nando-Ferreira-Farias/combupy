"""The tutorial and the how-to guides, followed step by step against the test container, as a reader
would: every step on them must work as written and print what the page shows (see
`tests.runnable_docs`)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.pool import NullPool

from tests.runnable_docs import Block, Reader, blocks, toctree

DOCS = Path(__file__).resolve().parents[1] / "docs"


@contextmanager
def new_database(postgres: str, template: str | None = None) -> Iterator[str]:
    """The URL of a new database in the test container, a copy of `template` if given, which is
    dropped afterwards."""
    name = f"docs_{uuid.uuid4().hex[:12]}"
    admin = sa.create_engine(postgres, poolclass=NullPool, isolation_level="AUTOCOMMIT")
    copy = "" if template is None else f' TEMPLATE "{template}"'
    with admin.connect() as connection:
        connection.execute(sa.text(f'CREATE DATABASE "{name}"{copy}'))
    try:
        yield sa.make_url(postgres).set(database=name).render_as_string(hide_password=False)
    finally:
        with admin.connect() as connection:
            connection.execute(sa.text(f'DROP DATABASE "{name}" WITH (FORCE)'))


@pytest.fixture(scope="module")
def tutorial(postgres: str, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Reader]:
    """A reader who has followed the tutorial, with a database of their own."""
    with new_database(postgres) as url:
        reader = Reader(tmp_path_factory.mktemp("tutorial"), database_url=url)
        for page in toctree(DOCS / "tutorial" / "index.md"):
            reader.follow(page)
        yield reader


def test_the_tutorial_goes_from_a_new_project_to_serving_its_registry_and_time_series(
    tutorial: Reader,
) -> None:
    steps = iter(tutorial.commands)

    for step in [
        "combupy startproject grid",
        "export COMBUPY_DATABASE_URL",
        "combupy makemigrations",
        "combupy migrate",
        "combupy validate",
        "combupy apply",
        "combupy apply --execute",
        "python",
        # Time series, on the tutorial's entities: a ticker in the ticker files, then a load and
        # queries.
        "combupy migrate",
        "combupy validate",
        "combupy apply --execute",
        "python",
        # The HTTP API, serving the registry and the time series.
        "combupy runserver",
        "curl",
    ]:
        assert any(command.startswith(step) for command in steps), step


HOW_TO_GUIDES = [
    "correct-a-source",
    "split-an-entity-type",
    "insert-a-level",
    "load-forecasts",
    "record-revisions",
    "add-a-dimension",
    "share-a-data-table",
]


def test_the_how_to_guides_index_lists_the_guides_that_run() -> None:
    assert toctree(DOCS / "howto" / "index.md") == [
        DOCS / "howto" / f"{guide}.md" for guide in HOW_TO_GUIDES
    ]


@pytest.mark.parametrize("guide", HOW_TO_GUIDES)
def test_a_how_to_guide_runs_on_the_project_the_tutorial_builds(
    tutorial: Reader, postgres: str, tmp_path: Path, guide: str
) -> None:
    """Each guide starts from where the tutorial ends: its project, and a copy of its database."""
    template = sa.make_url(tutorial.database_url).database
    with new_database(postgres, template=template) as url:
        reader = tutorial.copy(tmp_path / "work", database_url=url)

        reader.follow(DOCS / "howto" / f"{guide}.md")


def quick_start(tmp_path: Path) -> list[Block]:
    """The code blocks of the README's quick start, the PyPI page's."""
    readme = (DOCS.parent / "README.md").read_text()
    section = readme.partition("\n## Quick start\n")[2].partition("\n## ")[0]
    page = tmp_path / "quick-start.md"
    page.write_text(section)
    return blocks(page)


def test_the_readme_quick_start_runs_the_tutorial_s_commands(
    tutorial: Reader, tmp_path: Path
) -> None:
    """The quick start is a summary of the tutorial, so the tutorial checks its commands."""
    commands = [
        line
        for block in quick_start(tmp_path)
        if block.language == "console"
        for line in block.content.splitlines()
    ]

    assert "combupy apply --execute" in commands
    for command in commands:
        assert command in tutorial.commands, command


def test_the_readme_quick_start_reads_the_tutorial_s_registry(
    tutorial: Reader, tmp_path: Path
) -> None:
    [code] = [block.content for block in quick_start(tmp_path) if block.language == "python"]

    result = tutorial.process(["python", "-c", code])

    assert result.returncode == 0, result.stdout
    assert result.stdout == "cl.commune.antuco Antuco\ncl.commune.chillan Chillán\n"
