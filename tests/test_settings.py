from __future__ import annotations

import pytest

from combupy.conf import SettingsError, load_settings
from tests.support import Project


def test_time_zone_defaults_to_utc(project: Project) -> None:
    assert load_settings().TIME_ZONE == "UTC"


def test_tool_combupy_overrides_the_default(project: Project) -> None:
    project.write(
        "pyproject.toml",
        """
        [tool.combupy]
        time_zone = "America/Santiago"
        """,
    )

    assert load_settings().TIME_ZONE == "America/Santiago"


def test_settings_module_overrides_tool_combupy(project: Project) -> None:
    project.write(
        "pyproject.toml",
        """
        [tool.combupy]
        settings_module = "demo.settings"
        time_zone = "America/Santiago"
        """,
    )
    project.write("demo/__init__.py", "")
    project.write("demo/settings.py", 'TIME_ZONE = "Europe/Madrid"\n')

    assert load_settings().TIME_ZONE == "Europe/Madrid"


def test_environment_variable_overrides_the_settings_module(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    project.write(
        "pyproject.toml",
        """
        [tool.combupy]
        settings_module = "demo.settings"
        time_zone = "America/Santiago"
        """,
    )
    project.write("demo/__init__.py", "")
    project.write("demo/settings.py", 'TIME_ZONE = "Europe/Madrid"\n')
    monkeypatch.setenv("COMBUPY_TIME_ZONE", "Asia/Tokyo")

    assert load_settings().TIME_ZONE == "Asia/Tokyo"


def test_an_environment_variable_can_name_the_settings_module(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    project.write("demo/__init__.py", "")
    project.write("demo/settings.py", 'TIME_ZONE = "Europe/Madrid"\n')
    monkeypatch.setenv("COMBUPY_SETTINGS_MODULE", "demo.settings")

    assert load_settings().TIME_ZONE == "Europe/Madrid"


def test_an_environment_variable_separates_module_names_with_commas(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COMBUPY_MODELS", "demo.geography, demo.plants")

    assert load_settings().MODELS == ("demo.geography", "demo.plants")


def test_module_names_must_be_a_list(project: Project) -> None:
    pyproject = project.write(
        "pyproject.toml",
        """
        [tool.combupy]
        models = "demo.models"
        """,
    )

    with pytest.raises(SettingsError) as raised:
        load_settings()

    assert str(raised.value) == (
        f"MODELS (from [tool.combupy] in {pyproject}): 'demo.models' is not a list of module names"
    )


def test_folders_default_to_data_and_migrations_in_the_project_root(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    project.write("pyproject.toml", "[tool.combupy]\n")
    (project.root / "src").mkdir()
    monkeypatch.chdir(project.root / "src")

    settings = load_settings()

    assert settings.DATA_DIR == project.root / "data"
    assert settings.MIGRATIONS_DIR == project.root / "migrations"


def test_registry_schema_defaults_to_registry(project: Project) -> None:
    assert load_settings().REGISTRY_SCHEMA == "registry"


def test_an_unknown_key_in_tool_combupy_is_an_error(project: Project) -> None:
    pyproject = project.write(
        "pyproject.toml",
        """
        [tool.combupy]
        timezone = "America/Santiago"
        """,
    )

    with pytest.raises(SettingsError) as raised:
        load_settings()

    assert str(raised.value) == f"[tool.combupy] in {pyproject}: unknown setting 'timezone'"


def test_a_malformed_pyproject_is_an_error(project: Project) -> None:
    pyproject = project.write("pyproject.toml", "[tool.combupy\n")

    with pytest.raises(SettingsError) as raised:
        load_settings()

    assert str(raised.value).startswith(f"{pyproject} is not valid TOML: ")
