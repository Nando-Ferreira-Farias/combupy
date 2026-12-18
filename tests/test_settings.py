from __future__ import annotations

from datetime import timedelta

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


def test_the_module_of_the_project_s_routes_is_unset_by_default(project: Project) -> None:
    assert load_settings().ROOT_URLCONF is None


def test_an_environment_variable_names_the_module_of_the_project_s_routes(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COMBUPY_ROOT_URLCONF", "grid.urls")

    assert load_settings().ROOT_URLCONF == "grid.urls"


@pytest.mark.parametrize("written", ["['grid.urls']", "''", "'grid urls'", "'grid..urls'"])
def test_the_module_of_the_project_s_routes_must_be_a_module_name(
    project: Project, written: str
) -> None:
    project.write("demo/__init__.py", "")
    project.write("demo/settings.py", f"ROOT_URLCONF = {written}\n")

    with pytest.raises(SettingsError) as raised:
        load_settings("demo.settings")

    assert str(raised.value) == f"ROOT_URLCONF (from demo.settings): {written} is not a module name"


def test_a_page_of_a_list_holds_100_results_by_default_and_at_most_1000(project: Project) -> None:
    settings = load_settings()

    assert settings.API_PAGE_LIMIT == 100
    assert settings.API_MAX_PAGE_LIMIT == 1000


def test_the_page_limits_are_whole_numbers_from_the_environment_or_the_settings_module(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    project.write("demo/__init__.py", "")
    project.write("demo/settings.py", "API_MAX_PAGE_LIMIT = 5000\n")
    monkeypatch.setenv("COMBUPY_API_PAGE_LIMIT", " 250 ")

    settings = load_settings("demo.settings")

    assert settings.API_PAGE_LIMIT == 250
    assert settings.API_MAX_PAGE_LIMIT == 5000


def test_a_point_response_holds_at_most_a_million_rows_by_default(project: Project) -> None:
    assert load_settings().API_MAX_POINTS == 1_000_000


def test_the_point_cap_is_a_whole_number_from_the_environment_or_the_settings_module(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    project.write("demo/__init__.py", "")
    project.write("demo/settings.py", "API_MAX_POINTS = 50_000\n")

    assert load_settings("demo.settings").API_MAX_POINTS == 50_000
    monkeypatch.setenv("COMBUPY_API_MAX_POINTS", " 2000000 ")
    assert load_settings("demo.settings").API_MAX_POINTS == 2_000_000


def test_debug_is_off_by_default(project: Project) -> None:
    assert load_settings().DEBUG is False


def test_an_environment_variable_turns_debug_on(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COMBUPY_DEBUG", "on")

    assert load_settings().DEBUG is True


def test_no_origin_may_call_the_web_application_from_a_browser_by_default(
    project: Project,
) -> None:
    assert load_settings().CORS_ALLOWED_ORIGINS == ()


def test_an_environment_variable_separates_the_allowed_origins_with_commas(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(
        "COMBUPY_CORS_ALLOWED_ORIGINS", "https://dashboard.example.com, http://localhost:3000"
    )

    assert load_settings().CORS_ALLOWED_ORIGINS == (
        "https://dashboard.example.com",
        "http://localhost:3000",
    )


def test_tool_combupy_lists_the_allowed_origins(project: Project) -> None:
    project.write(
        "pyproject.toml",
        """
        [tool.combupy]
        cors_allowed_origins = ["https://dashboard.example.com", "http://[::1]:8080"]
        """,
    )

    assert load_settings().CORS_ALLOWED_ORIGINS == (
        "https://dashboard.example.com",
        "http://[::1]:8080",
    )


def test_the_database_s_connection_pool_defaults_to_5_connections_10_more_and_30_seconds(
    project: Project,
) -> None:
    settings = load_settings()

    assert settings.DATABASE_POOL_SIZE == 5
    assert settings.DATABASE_POOL_MAX_OVERFLOW == 10
    assert settings.DATABASE_POOL_TIMEOUT == 30


def test_environment_variables_size_the_database_s_connection_pool(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COMBUPY_DATABASE_POOL_SIZE", "20")
    monkeypatch.setenv("COMBUPY_DATABASE_POOL_MAX_OVERFLOW", "0")
    monkeypatch.setenv("COMBUPY_DATABASE_POOL_TIMEOUT", "5")

    settings = load_settings()

    assert settings.DATABASE_POOL_SIZE == 20
    assert settings.DATABASE_POOL_MAX_OVERFLOW == 0
    assert settings.DATABASE_POOL_TIMEOUT == 5


@pytest.mark.parametrize(
    "origin",
    [
        "*",
        "dashboard.example.com",
        "https://dashboard.example.com/",
        "https://dashboard.example.com/charts",
        "https://dashboard.example.com?a",
        "https://Dashboard.example.com",
        "http://localhost:port",
        "https://me@dashboard.example.com",
    ],
)
def test_an_allowed_origin_is_a_scheme_a_host_and_an_optional_port_in_lower_case(
    project: Project, monkeypatch: pytest.MonkeyPatch, origin: str
) -> None:
    monkeypatch.setenv("COMBUPY_CORS_ALLOWED_ORIGINS", f"http://localhost:3000,{origin}")

    with pytest.raises(SettingsError) as raised:
        load_settings()

    assert str(raised.value) == (
        f"CORS_ALLOWED_ORIGINS (from COMBUPY_CORS_ALLOWED_ORIGINS): {origin!r} is not an origin"
    )


@pytest.mark.parametrize(
    ("variable", "written", "problem"),
    [
        ("DEBUG", "maybe", "'maybe' is not true or false"),
        ("CORS_ALLOWED_ORIGINS", "*", "'*' is not an origin"),
        ("DATABASE_POOL_SIZE", "many", "'many' is not a whole number above zero"),
        ("DATABASE_POOL_SIZE", "0", "0 is not a whole number above zero"),
        ("DATABASE_POOL_SIZE", "2.5", "'2.5' is not a whole number above zero"),
        ("DATABASE_POOL_MAX_OVERFLOW", "-1", "-1 is not a whole number, zero or more"),
        ("DATABASE_POOL_MAX_OVERFLOW", "none", "'none' is not a whole number, zero or more"),
        ("DATABASE_POOL_TIMEOUT", "0", "0 is not a whole number above zero"),
        ("DATABASE_POOL_TIMEOUT", "30s", "'30s' is not a whole number above zero"),
        ("API_PAGE_LIMIT", "many", "'many' is not a whole number above zero"),
        ("API_PAGE_LIMIT", "0", "0 is not a whole number above zero"),
        ("API_MAX_PAGE_LIMIT", "-5", "-5 is not a whole number above zero"),
        ("API_MAX_PAGE_LIMIT", "2.5", "'2.5' is not a whole number above zero"),
        ("API_MAX_POINTS", "1e6", "'1e6' is not a whole number above zero"),
        ("API_MAX_POINTS", "0", "0 is not a whole number above zero"),
    ],
)
def test_an_unreadable_web_application_setting_is_an_error(
    project: Project, monkeypatch: pytest.MonkeyPatch, variable: str, written: str, problem: str
) -> None:
    monkeypatch.setenv(f"COMBUPY_{variable}", written)

    with pytest.raises(SettingsError) as raised:
        load_settings()

    assert str(raised.value) == f"{variable} (from COMBUPY_{variable}): {problem}"


@pytest.mark.parametrize(
    ("name", "written", "problem"),
    [
        ("DEBUG", "'yes'", "'yes' is not true or false"),
        (
            "CORS_ALLOWED_ORIGINS",
            "'https://dashboard.example.com'",
            "'https://dashboard.example.com' is not a list of origins",
        ),
        ("CORS_ALLOWED_ORIGINS", "[None]", "[None] is not a list of origins"),
        ("DATABASE_POOL_SIZE", "True", "True is not a whole number above zero"),
        ("DATABASE_POOL_SIZE", "'5'", "'5' is not a whole number above zero"),
        ("DATABASE_POOL_MAX_OVERFLOW", "2.0", "2.0 is not a whole number, zero or more"),
        ("DATABASE_POOL_TIMEOUT", "-30", "-30 is not a whole number above zero"),
        ("API_PAGE_LIMIT", "True", "True is not a whole number above zero"),
        ("API_PAGE_LIMIT", "100.0", "100.0 is not a whole number above zero"),
        ("API_MAX_PAGE_LIMIT", "'1000'", "'1000' is not a whole number above zero"),
        ("API_MAX_POINTS", "1e6", "1000000.0 is not a whole number above zero"),
        ("API_MAX_POINTS", "False", "False is not a whole number above zero"),
    ],
)
def test_a_malformed_web_application_setting_in_the_settings_module_is_an_error(
    project: Project, name: str, written: str, problem: str
) -> None:
    project.write("demo/__init__.py", "")
    project.write("demo/settings.py", f"{name} = {written}\n")

    with pytest.raises(SettingsError) as raised:
        load_settings("demo.settings")

    assert str(raised.value) == f"{name} (from demo.settings): {problem}"


def test_the_default_page_limit_can_t_exceed_the_maximum(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COMBUPY_API_PAGE_LIMIT", "2000")

    with pytest.raises(SettingsError) as raised:
        load_settings()

    assert str(raised.value) == (
        "API_PAGE_LIMIT is 2000, but a page holds at most API_MAX_PAGE_LIMIT results, 1000"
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


def test_time_series_are_off_by_default_with_a_timeseries_schema_and_chunks_of_7_days(
    project: Project,
) -> None:
    settings = load_settings()

    assert settings.TIMESERIES is False
    assert settings.TIMESERIES_SCHEMA == "timeseries"
    assert settings.TIMESERIES_CHUNK_INTERVAL == timedelta(days=7)


def test_environment_variables_turn_time_series_on_and_set_their_schema_and_chunks(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COMBUPY_TIMESERIES", "true")
    monkeypatch.setenv("COMBUPY_TIMESERIES_SCHEMA", "series")
    monkeypatch.setenv("COMBUPY_TIMESERIES_CHUNK_INTERVAL", "12 hours")

    settings = load_settings()

    assert settings.TIMESERIES is True
    assert settings.TIMESERIES_SCHEMA == "series"
    assert settings.TIMESERIES_CHUNK_INTERVAL == timedelta(hours=12)


@pytest.mark.parametrize(
    ("written", "on"),
    [("true", True), ("false", False), ("1", True), ("0", False), ("Yes", True), ("off", False)],
)
def test_an_environment_variable_turns_time_series_on_or_off(
    project: Project, monkeypatch: pytest.MonkeyPatch, written: str, on: bool
) -> None:
    monkeypatch.setenv("COMBUPY_TIMESERIES", written)

    assert load_settings().TIMESERIES is on


@pytest.mark.parametrize(
    ("written", "length"),
    [
        ("7 days", timedelta(days=7)),
        ("1 day", timedelta(days=1)),
        ("2 weeks", timedelta(weeks=2)),
        ("1 day 12 hours", timedelta(hours=36)),
        ("30 minutes", timedelta(minutes=30)),
    ],
)
def test_tool_combupy_gives_the_chunk_interval_as_text(
    project: Project, written: str, length: timedelta
) -> None:
    project.write(
        "pyproject.toml",
        f"""
        [tool.combupy]
        timeseries = true
        timeseries_chunk_interval = "{written}"
        """,
    )

    settings = load_settings()

    assert settings.TIMESERIES is True
    assert settings.TIMESERIES_CHUNK_INTERVAL == length


def test_the_settings_module_gives_the_chunk_interval_as_a_timedelta(project: Project) -> None:
    project.write("demo/__init__.py", "")
    project.write(
        "demo/settings.py",
        """
        from datetime import timedelta

        TIMESERIES_CHUNK_INTERVAL = timedelta(days=1)
        """,
    )

    assert load_settings("demo.settings").TIMESERIES_CHUNK_INTERVAL == timedelta(days=1)


@pytest.mark.parametrize(
    ("variable", "written", "problem"),
    [
        ("TIMESERIES", "maybe", "'maybe' is not true or false"),
        ("TIMESERIES_CHUNK_INTERVAL", "soon", "'soon' is not a length of time"),
        ("TIMESERIES_CHUNK_INTERVAL", "7", "'7' is not a length of time"),
        ("TIMESERIES_CHUNK_INTERVAL", "0 days", "'0 days' is not a length of time"),
    ],
)
def test_an_unreadable_time_series_setting_is_an_error(
    project: Project, monkeypatch: pytest.MonkeyPatch, variable: str, written: str, problem: str
) -> None:
    monkeypatch.setenv(f"COMBUPY_{variable}", written)

    with pytest.raises(SettingsError) as raised:
        load_settings()

    assert str(raised.value) == f"{variable} (from COMBUPY_{variable}): {problem}"


def test_time_series_need_a_schema_other_than_the_registry_s(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COMBUPY_REGISTRY_SCHEMA", "timeseries")
    assert load_settings().REGISTRY_SCHEMA == "timeseries"  # While time series are off.
    monkeypatch.setenv("COMBUPY_TIMESERIES", "on")

    with pytest.raises(SettingsError) as raised:
        load_settings()

    assert str(raised.value) == (
        "TIMESERIES_SCHEMA is 'timeseries', but time series need a schema of their own, neither"
        " REGISTRY_SCHEMA nor public"
    )


def test_time_series_can_t_be_in_the_public_schema(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    """public is on every search path, where makemigrations would see the data tables."""
    monkeypatch.setenv("COMBUPY_TIMESERIES", "on")
    monkeypatch.setenv("COMBUPY_TIMESERIES_SCHEMA", "public")

    with pytest.raises(SettingsError) as raised:
        load_settings()

    assert str(raised.value) == (
        "TIMESERIES_SCHEMA is 'public', but time series need a schema of their own, neither"
        " REGISTRY_SCHEMA nor public"
    )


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
