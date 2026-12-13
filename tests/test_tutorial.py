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

from tests.runnable_docs import Reader, toctree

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


def test_the_tutorial_goes_from_a_new_project_to_reading_the_registry_as_of_an_instant(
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
    ]:
        assert any(command.startswith(step) for command in steps), step
