"""combupy's settings: where they are written, which value wins, and whether it is valid.

Settings are read from four places, each overriding the ones before it:

1. the defaults below;
2. the `[tool.combupy]` table of the project's `pyproject.toml` (keys in lower case);
3. the settings module (upper-case module attributes);
4. `COMBUPY_<NAME>` environment variables.

To add a setting, add it to `SETTINGS` and give `Settings` a property for it.
"""

from __future__ import annotations

import importlib
import os
import sys
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from types import ModuleType
from typing import Any, cast
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from combupy.periods import length_parts

ENV_PREFIX = "COMBUPY_"
SETTINGS_MODULE = "SETTINGS_MODULE"
"""The setting that names the settings module. It can't be set in the settings module itself."""


class SettingsError(Exception):
    """Settings are missing or invalid."""


def text(value: Any) -> str:
    """A string."""
    if not isinstance(value, str):
        raise ValueError(f"{value!r} is not a string")
    return value


def time_zone(value: Any) -> str:
    """The name of a time zone of the IANA database, such as `America/Santiago`."""
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        raise ValueError(f"{value!r} is not a known time zone") from None
    return cast(str, value)


def folder(value: Any) -> Path:
    """A path to a folder, relative to the project's root unless it is absolute."""
    if not isinstance(value, str | os.PathLike):
        raise ValueError(f"{value!r} is not a path")
    return Path(value)


def module_name(value: Any) -> str:
    """A module name, importable from the project's root, such as `grid.urls`."""
    if not isinstance(value, str) or not all(part.isidentifier() for part in value.split(".")):
        raise ValueError(f"{value!r} is not a module name")
    return value


def module_names(value: Any) -> tuple[str, ...]:
    """A list of module names, each importable from the project's root."""
    if not isinstance(value, list | tuple) or not all(isinstance(name, str) for name in value):
        raise ValueError(f"{value!r} is not a list of module names")
    return tuple(value)


def boolean(value: Any) -> bool:
    """`True` or `False` (`true` or `false` in `pyproject.toml`)."""
    if not isinstance(value, bool):
        raise ValueError(f"{value!r} is not true or false")
    return value


def positive_integer(value: Any) -> int:
    """A whole number greater than zero, such as `100`."""
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValueError(f"{value!r} is not a whole number greater than zero")
    return value


_INTERVAL_UNITS = ("week", "day", "hour", "minute")


def interval(value: Any) -> timedelta:
    """A length of time: a `datetime.timedelta`, or a text such as `7 days`, `12 hours` or
    `1 day 12 hours`, in weeks, days, hours and minutes."""
    length = value
    parts = length_parts(value, _INTERVAL_UNITS) if isinstance(value, str) else None
    if parts is not None:
        length = sum((timedelta(**{f"{unit}s": number}) for number, unit in parts), timedelta(0))
    if not isinstance(length, timedelta) or length <= timedelta(0):
        raise ValueError(f"{value!r} is not a length of time")
    return length


def yes_or_no(variable: str) -> bool | str:
    """`true` or `false`, `1` or `0`, `yes` or `no`, or `on` or `off`, in any case."""
    word = variable.strip().lower()
    if word in ("true", "1", "yes", "on"):
        return True
    if word in ("false", "0", "no", "off"):
        return False
    return variable  # `boolean` says why it isn't one.


def whole_number(variable: str) -> int | str:
    """A whole number, such as `100`."""
    try:
        return int(variable.strip())
    except ValueError:
        return variable  # `positive_integer` says why it isn't one.


def comma_separated(variable: str) -> list[str]:
    """Its items separated by commas, such as `grid.models,grid.more_models`."""
    return [item.strip() for item in variable.split(",") if item.strip()]


@dataclass(frozen=True)
class Setting:
    """A setting combupy knows: its name, its default and how a value is checked."""

    name: str
    default: Any
    check: Callable[[Any], Any]
    """Returns the value to use, or raises ValueError saying why the value is invalid."""
    from_env: Callable[[str], Any] = str
    """Turns an environment variable into a value for `check`."""


SETTINGS = (
    Setting("DATABASE_URL", None, text),
    Setting("TIME_ZONE", "UTC", time_zone),
    Setting("MODELS", (), module_names, comma_separated),
    Setting("DATA_DIR", Path("data"), folder),
    Setting("MIGRATIONS_DIR", Path("migrations"), folder),
    Setting("REGISTRY_SCHEMA", "registry", text),
    Setting("COMMANDS", (), module_names, comma_separated),
    Setting("TIMESERIES", False, boolean, yes_or_no),
    Setting("TIMESERIES_SCHEMA", "timeseries", text),
    Setting("TIMESERIES_CHUNK_INTERVAL", timedelta(days=7), interval),
    Setting("ROOT_URLCONF", None, module_name),
    Setting("API_PAGE_LIMIT", 100, positive_integer, whole_number),
    Setting("API_MAX_PAGE_LIMIT", 1000, positive_integer, whole_number),
)
KNOWN = {setting.name: setting for setting in SETTINGS}


@dataclass(frozen=True)
class Written:
    """A setting's value as written, and where it was written."""

    value: Any
    source: str


class Settings:
    """A project's combupy settings, checked."""

    def __init__(self, root: Path, written: Mapping[str, Written]) -> None:
        self.root = root
        """The project's root directory: relative folders start here, and modules import from it."""
        self._written = written
        self._values: dict[str, Any] = {}
        for setting in SETTINGS:
            if setting.name not in written:
                self._values[setting.name] = setting.default
                continue
            try:
                self._values[setting.name] = setting.check(written[setting.name].value)
            except ValueError as error:
                raise self._error(setting.name, str(error)) from None
        # makemigrations compares every table on the search path, where the registry schema and
        # public are, and data tables are made at runtime, so it must not see them.
        if self.TIMESERIES and self.TIMESERIES_SCHEMA in (self.REGISTRY_SCHEMA, "public"):
            raise SettingsError(
                f"TIMESERIES_SCHEMA is {self.TIMESERIES_SCHEMA!r}, but time series need a schema"
                " of their own, neither REGISTRY_SCHEMA nor public"
            )
        if self.API_PAGE_LIMIT > self.API_MAX_PAGE_LIMIT:
            raise SettingsError(
                f"API_PAGE_LIMIT is {self.API_PAGE_LIMIT}, but a page holds at most"
                f" API_MAX_PAGE_LIMIT results, {self.API_MAX_PAGE_LIMIT}"
            )

    @property
    def DATABASE_URL(self) -> str:
        """The URL of the project's PostgreSQL database, such as
        `postgresql://user:password@localhost/grid`. combupy connects with psycopg, whatever
        driver the URL names. Reading it while unset is an error, so only the commands that use
        the database need it."""
        if not self._values["DATABASE_URL"]:
            raise SettingsError(
                "DATABASE_URL is not set. Set the COMBUPY_DATABASE_URL environment variable,"
                " DATABASE_URL in the settings module or database_url in [tool.combupy]."
            )
        return cast(str, self._values["DATABASE_URL"])

    @property
    def TIME_ZONE(self) -> str:
        """The time zone in which plain dates mean local days (default UTC)."""
        return cast(str, self._values["TIME_ZONE"])

    @property
    def MODELS(self) -> tuple[str, ...]:
        """The modules that declare the project's catalog."""
        return cast(tuple[str, ...], self._values["MODELS"])

    @property
    def DATA_DIR(self) -> Path:
        """The folder of the project's dataset folders (default `data`)."""
        return self.root / cast(Path, self._values["DATA_DIR"])

    @property
    def MIGRATIONS_DIR(self) -> Path:
        """The folder of the project's migrations (default `migrations`)."""
        return self.root / cast(Path, self._values["MIGRATIONS_DIR"])

    @property
    def REGISTRY_SCHEMA(self) -> str:
        """The PostgreSQL schema that holds the registry (default `registry`)."""
        return cast(str, self._values["REGISTRY_SCHEMA"])

    @property
    def COMMANDS(self) -> tuple[str, ...]:
        """The modules of the project's own `combupy` commands."""
        return cast(tuple[str, ...], self._values["COMMANDS"])

    @property
    def TIMESERIES(self) -> bool:
        """Whether the project has time series (default off). They need `combupy[timeseries]` and
        a database with TimescaleDB."""
        return cast(bool, self._values["TIMESERIES"])

    @property
    def TIMESERIES_SCHEMA(self) -> str:
        """The PostgreSQL schema that holds the time series (default `timeseries`)."""
        return cast(str, self._values["TIMESERIES_SCHEMA"])

    @property
    def TIMESERIES_CHUNK_INTERVAL(self) -> timedelta:
        """The length of time each chunk of a data table covers (default 7 days)."""
        return cast(timedelta, self._values["TIMESERIES_CHUNK_INTERVAL"])

    @property
    def ROOT_URLCONF(self) -> str | None:
        """The module of the project's routes, such as `grid.urls`: the web application serves
        the routes of its `urlpatterns` list. `startproject` writes one."""
        return cast(str | None, self._values["ROOT_URLCONF"])

    @property
    def API_PAGE_LIMIT(self) -> int:
        """The number of results a page of a list of the HTTP API holds when the request gives no
        `limit` (default 100)."""
        return cast(int, self._values["API_PAGE_LIMIT"])

    @property
    def API_MAX_PAGE_LIMIT(self) -> int:
        """The most results a page of a list of the HTTP API holds: the largest `limit` a request
        may give (default 1000)."""
        return cast(int, self._values["API_MAX_PAGE_LIMIT"])

    def import_models(self) -> list[ModuleType]:
        """Import the MODELS modules."""
        return [self._import("MODELS", name) for name in self.MODELS]

    def import_commands(self) -> list[ModuleType]:
        """Import the COMMANDS modules."""
        return [self._import("COMMANDS", name) for name in self.COMMANDS]

    def import_urlconf(self) -> ModuleType:
        """Import the ROOT_URLCONF module."""
        if self.ROOT_URLCONF is None:
            raise SettingsError(
                "ROOT_URLCONF is not set, so the web application has no routes. Set ROOT_URLCONF"
                " in the settings module to the module of the project's routes, such as"
                " grid.urls."
            )
        return self._import("ROOT_URLCONF", self.ROOT_URLCONF)

    def _import(self, name: str, module: str) -> ModuleType:
        """Import the module `module`, which the setting `name` names."""
        try:
            return import_from_project(self.root, module)
        except ImportError as error:
            raise self._error(name, f"cannot import {module!r} ({error})") from None

    def _error(self, name: str, problem: str) -> SettingsError:
        return SettingsError(f"{name} (from {self._written[name].source}): {problem}")


def load_settings(settings_module: str | None = None) -> Settings:
    """Load the settings of the project in the current directory.

    The settings module is `settings_module` if given, else the one COMBUPY_SETTINGS_MODULE
    names, else the one `settings_module` names in `[tool.combupy]`. A project doesn't need one.
    """
    root, pyproject = find_project()
    from_pyproject = read_pyproject(pyproject) if pyproject else {}
    from_environment = read_environment()
    if settings_module is None:
        pointer = from_environment.get(SETTINGS_MODULE) or from_pyproject.get(SETTINGS_MODULE)
        settings_module = pointer.value if pointer else None
    from_module = read_module(root, settings_module) if settings_module else {}
    return Settings(root, {**from_pyproject, **from_module, **from_environment})


def find_project() -> tuple[Path, Path | None]:
    """The project's root and its `pyproject.toml`.

    The root is the nearest directory, from the current one upwards, whose `pyproject.toml` has a
    `[tool.combupy]` table. Without one, the current directory is the root.
    """
    cwd = Path.cwd()
    for directory in (cwd, *cwd.parents):
        pyproject = directory / "pyproject.toml"
        if pyproject.is_file() and "combupy" in load_toml(pyproject).get("tool", {}):
            return directory, pyproject
    return cwd, None


def load_toml(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as file:
            return tomllib.load(file)
    except tomllib.TOMLDecodeError as error:
        raise SettingsError(f"{path} is not valid TOML: {error}") from None


def read_pyproject(pyproject: Path) -> dict[str, Written]:
    source = f"[tool.combupy] in {pyproject}"
    written = {}
    for key, value in load_toml(pyproject)["tool"]["combupy"].items():
        name = key.upper()
        if name not in KNOWN and name != SETTINGS_MODULE:
            raise SettingsError(f"{source}: unknown setting {key!r}")
        written[name] = Written(value, source)
    return written


def read_module(root: Path, module_name: str) -> dict[str, Written]:
    try:
        module = import_from_project(root, module_name)
    except ImportError as error:
        raise SettingsError(
            f"cannot import the settings module {module_name!r} ({error})"
        ) from None
    return {
        name: Written(getattr(module, name), module_name) for name in dir(module) if name in KNOWN
    }


def read_environment() -> dict[str, Written]:
    written = {}
    for variable, value in os.environ.items():
        if not variable.startswith(ENV_PREFIX):
            continue
        name = variable.removeprefix(ENV_PREFIX)
        if name in KNOWN:
            written[name] = Written(KNOWN[name].from_env(value), variable)
        elif name == SETTINGS_MODULE:
            written[name] = Written(value, variable)
    return written


def import_from_project(root: Path, module_name: str) -> ModuleType:
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    return importlib.import_module(module_name)
