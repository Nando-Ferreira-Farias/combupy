"""The reader that follows the documentation's runnable pages (`tests.runnable_docs`): a page passes
only if every step on it works as written, and shows what it really prints."""

from __future__ import annotations

import textwrap
from pathlib import Path

import httpx2
import pytest

from tests.runnable_docs import Reader, StepFailed

TAB = "\t"


def page(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "page.md"
    path.write_text(textwrap.dedent(text).lstrip())
    return path


@pytest.fixture
def reader(tmp_path: Path) -> Reader:
    work = tmp_path / "work"
    work.mkdir()
    return Reader(work, database_url="postgresql://test-database/registry")


def test_a_page_s_files_are_written_and_its_commands_run_in_order(
    tmp_path: Path, reader: Reader
) -> None:
    reader.follow(
        page(
            tmp_path,
            """
            # A page

            Write a script:

            ```{code-block} python
            :caption: `greetings/hello.py`

            import os
            print(os.environ["GREETING"], "from", os.path.basename(os.getcwd()))
            ```

            Then run it:

            ```console
            $ cd greetings
            $ export GREETING=Hola
            $ python hello.py
            Hola from greetings
            ```
            """,
        )
    )

    assert reader.commands == ["cd greetings", "export GREETING=Hola", "python hello.py"]
    assert reader.cwd == reader.root / "greetings"


def test_a_command_must_print_what_the_page_shows(tmp_path: Path, reader: Reader) -> None:
    text = """
        ```console
        $ python -c "print('Hello')"
        Goodbye
        ```
        """

    with pytest.raises(StepFailed, match=r"page.md:2: .* printed:\nHello\n"):
        reader.follow(page(tmp_path, text))


def test_a_command_that_prints_what_the_page_doesn_t_show_fails(
    tmp_path: Path, reader: Reader
) -> None:
    text = """
        ```console
        $ python -c "print('Hello')"
        ```
        """

    with pytest.raises(StepFailed, match="printed"):
        reader.follow(page(tmp_path, text))


def test_three_dots_in_what_the_page_shows_match_anything(tmp_path: Path, reader: Reader) -> None:
    reader.follow(
        page(
            tmp_path,
            """
            ```console
            $ python -c "import uuid; print(f'Wrote {uuid.uuid4().hex}_first.py')"
            Wrote ..._first.py
            ```
            """,
        )
    )


def test_a_command_must_succeed(tmp_path: Path, reader: Reader) -> None:
    text = """
        ```console
        $ python -c "raise SystemExit(1)"
        ```
        """

    with pytest.raises(StepFailed, match="exited with 1"):
        reader.follow(page(tmp_path, text))


def test_a_command_may_fail_with_the_error_the_page_shows(tmp_path: Path, reader: Reader) -> None:
    reader.follow(
        page(
            tmp_path,
            """
            ```console
            $ combupy apply
            combupy: error: there is no dataset folder ...
            ```
            """,
        )
    )


def test_a_python_session_runs_in_the_working_folder_across_its_blocks(
    tmp_path: Path, reader: Reader
) -> None:
    reader.follow(
        page(
            tmp_path,
            """
            ```{code-block} python
            :caption: `greetings.py`

            HELLO = "Hola"
            ```

            Start Python, and import the module:

            ```pycon
            >>> import greetings
            ```

            Its greeting is the Spanish one:

            ```pycon
            >>> greetings.HELLO
            'Hola'
            ```
            """,
        )
    )


def test_a_python_session_must_print_what_the_page_shows(tmp_path: Path, reader: Reader) -> None:
    text = """
        ```pycon
        >>> greeting = "Hola"
        ```

        ```pycon
        >>> greeting
        'Hello'
        ```
        """

    with pytest.raises(StepFailed, match=r"(?s)page.md\", line 6.*Expected:\n    'Hello'"):
        reader.follow(page(tmp_path, text))


def test_a_command_ends_a_python_session(tmp_path: Path, reader: Reader) -> None:
    text = """
        ```pycon
        >>> greeting = "Hola"
        ```

        ```console
        $ python -c "print('Hola')"
        Hola
        ```

        ```pycon
        >>> greeting
        'Hola'
        ```
        """

    with pytest.raises(StepFailed, match="NameError"):
        reader.follow(page(tmp_path, text))


def test_lines_are_added_at_the_start_or_end_of_a_function_of_a_file_named_by_a_pattern(
    tmp_path: Path, reader: Reader
) -> None:
    reader.follow(
        page(
            tmp_path,
            """
            ```{code-block} python
            :caption: `migrations/3f2a_split.py`

            def upgrade() -> None:
                # Generated.
                print("generated upgrade")
                # End of the generated lines.


            def downgrade() -> None:
                print("generated downgrade")
            ```

            ```{code-block} python
            :caption: At the end of `upgrade()` in `migrations/*_split.py`

                print("added at the end")
            ```

            ```{code-block} python
            :caption: At the start of `downgrade()` in `migrations/*_split.py`

                print("added at the start")
            ```

            ```{code-block} python
            :caption: `run.py`

            import runpy

            migration = runpy.run_path("migrations/3f2a_split.py")
            migration["upgrade"]()
            migration["downgrade"]()
            ```

            ```console
            $ python run.py
            generated upgrade
            added at the end
            added at the start
            generated downgrade
            ```
            """,
        )
    )

    assert (reader.root / "migrations/3f2a_split.py").read_text() == textwrap.dedent(
        """\
        def upgrade() -> None:
            # Generated.
            print("generated upgrade")
            print("added at the end")
            # End of the generated lines.


        def downgrade() -> None:
            print("added at the start")
            print("generated downgrade")
        """
    )


def test_a_pattern_must_name_one_file(tmp_path: Path, reader: Reader) -> None:
    text = """
        ```{code-block} python
        :caption: At the end of `upgrade()` in `migrations/*_split.py`

            print("added at the end")
        ```
        """

    with pytest.raises(StepFailed, match=r"migrations/\*_split.py matches 0 files"):
        reader.follow(page(tmp_path, text))


def test_a_code_block_the_reader_can_t_run_fails_the_page(tmp_path: Path, reader: Reader) -> None:
    text = """
        ```python
        print("Hola")
        ```
        """

    with pytest.raises(StepFailed, match=r"page\.md:2: a 'python' block can't be run"):
        reader.follow(page(tmp_path, text))


def test_exporting_the_database_url_gives_the_test_database(tmp_path: Path, reader: Reader) -> None:
    reader.follow(
        page(
            tmp_path,
            """
            ```console
            $ export COMBUPY_DATABASE_URL=postgresql://user:password@localhost/grid
            $ python -c "import os; print(os.environ['COMBUPY_DATABASE_URL'])"
            postgresql://test-database/registry
            ```
            """,
        )
    )


def test_a_file_written_again_must_emphasize_the_lines_it_changes(
    tmp_path: Path, reader: Reader
) -> None:
    (reader.root / "settings.py").write_text('TIME_ZONE = "UTC"\nMODELS = ["grid.models"]\n')

    reader.follow(
        page(
            tmp_path,
            """
            ```{code-block} python
            :caption: `settings.py`
            :emphasize-lines: 1,3

            TIME_ZONE = "America/Santiago"
            MODELS = ["grid.models"]
            DATA_DIR = "data"
            ```
            """,
        )
    )

    assert (reader.root / "settings.py").read_text() == (
        'TIME_ZONE = "America/Santiago"\nMODELS = ["grid.models"]\nDATA_DIR = "data"\n'
    )


@pytest.mark.parametrize(
    ("emphasized", "new_text", "problem"),
    [
        ("", 'TIME_ZONE = "America/Santiago"\nMODELS = ["grid.models"]\n', "changes line 1"),
        ("2", 'TIME_ZONE = "America/Santiago"\nMODELS = ["grid.models"]\n', "changes line 1"),
        ("1", 'TIME_ZONE = "America/Santiago"\n', "removes 1 line"),
    ],
)
def test_a_file_written_again_must_not_change_lines_it_doesn_t_emphasize(
    tmp_path: Path, reader: Reader, emphasized: str, new_text: str, problem: str
) -> None:
    (reader.root / "settings.py").write_text('TIME_ZONE = "UTC"\nMODELS = ["grid.models"]\n')
    options = f":emphasize-lines: {emphasized}\n" if emphasized else ""
    text = f"```{{code-block}} python\n:caption: `settings.py`\n{options}\n{new_text}```\n"

    with pytest.raises(StepFailed, match=f"settings.py {problem}"):
        reader.follow(page(tmp_path, text))


def test_what_a_command_prints_may_end_without_a_newline(tmp_path: Path, reader: Reader) -> None:
    """As curl prints a JSON answer."""
    reader.follow(
        page(
            tmp_path,
            """
            ```console
            $ python -c "print('Hola', end='')"
            Hola
            ```
            """,
        )
    )


JSON_COMMAND = (
    """$ python -c 'import json; print(json.dumps({"results": [{"id": 1}], "next": None},"""
    """ separators=(",", ":")))'"""
)
"""A command that prints JSON on one line, as the HTTP API answers it."""


def test_a_command_that_prints_json_may_be_shown_indented(tmp_path: Path, reader: Reader) -> None:
    reader.follow(
        page(
            tmp_path,
            f"""
            ```console
            {JSON_COMMAND}
            {{
              "results": [
                {{"id": 1}}
              ],
              "next": null
            }}
            ```
            """,
        )
    )


@pytest.mark.parametrize(
    "shown",
    [
        '{"results": [{"id": 2}], "next": null}',
        '{"next": null, "results": [{"id": 1}]}',  # In another order.
    ],
)
def test_json_shown_indented_must_be_the_json_printed_in_its_order(
    tmp_path: Path, reader: Reader, shown: str
) -> None:
    text = f"```console\n{JSON_COMMAND}\n{shown}\n```\n"

    with pytest.raises(StepFailed, match="printed"):
        reader.follow(page(tmp_path, text))


SERVED_PROJECT = """
```console
$ combupy startproject demo
Created the demo project in demo.
$ cd demo
$ export COMBUPY_DATABASE_URL=postgresql://user:password@localhost/demo
```
"""
"""A page's steps that make a project the development server can serve."""

FETCH = (
    "python -c \"import urllib.request; print(urllib.request.urlopen('{url}').read().decode())\""
)
"""A command that prints what a URL answers."""


def served_page(tmp_path: Path, text: str) -> Path:
    """A page that makes a project, then follows the steps of `text`."""
    return page(tmp_path, SERVED_PROJECT + textwrap.dedent(text))


def test_the_development_server_serves_the_later_steps_of_its_page_at_the_page_s_address(
    tmp_path: Path, reader: Reader
) -> None:
    """The server runs at a free port, as if at the address the page shows, so that a page can
    show the default one, as a reader would run it."""
    fetch = FETCH.format(url="http://127.0.0.1:8000/api/entity-types")

    reader.follow(
        served_page(
            tmp_path,
            f"""
            ```console
            $ combupy runserver
            Serving the project at http://127.0.0.1:8000/
            OpenAPI document: http://127.0.0.1:8000/openapi.json
            ...
            ```

            In another terminal:

            ```console
            $ {fetch}
            {{"results":[],"next":null}}
            ```
            """,
        )
    )

    assert reader.commands[-2:] == ["combupy runserver", fetch]


def test_the_development_server_stops_at_the_end_of_its_page(
    tmp_path: Path, reader: Reader
) -> None:
    reader.follow(
        served_page(
            tmp_path,
            """
            ```console
            $ combupy runserver 127.0.0.1:8001
            ...
            ```
            """,
        )
    )

    [server] = reader.servers
    with pytest.raises(httpx2.TransportError):
        server.get("/openapi.json")


def test_the_development_server_must_print_what_the_page_shows_and_stops_when_it_doesn_t(
    tmp_path: Path, reader: Reader
) -> None:
    text = """
        ```console
        $ combupy runserver
        Serving the project at http://127.0.0.1:9000/
        ...
        ```
        """

    with pytest.raises(
        StepFailed, match=r"printed:\nServing the project at http://127.0.0.1:8000/"
    ):
        reader.follow(served_page(tmp_path, text))

    [server] = reader.servers
    with pytest.raises(httpx2.TransportError):
        server.get("/openapi.json")
