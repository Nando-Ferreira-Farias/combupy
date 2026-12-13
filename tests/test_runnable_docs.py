"""The reader that follows the documentation's runnable pages (`tests.runnable_docs`): a page passes
only if every step on it works as written, and shows what it really prints."""

from __future__ import annotations

import textwrap
from pathlib import Path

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
