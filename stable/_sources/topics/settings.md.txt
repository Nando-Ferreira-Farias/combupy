---
description: Where a combupy project's settings live - the settings module, pyproject.toml and environment variables - which one wins, the time zone, the database and its pool of connections, time series, the HTTP API, and how a project adds its own commands.
---

# Settings

A combupy project configures combupy through settings, as a Django project does. The
{doc}`settings reference </reference/settings>` lists every setting; this guide explains where they
are written and how a project uses them.

## Where settings are written

combupy reads each setting from four places, each overriding the ones before it:

1. its default;
2. the `[tool.combupy]` table of the project's `pyproject.toml`, with names in lower case;
3. the settings module, as upper-case module attributes;
4. `COMBUPY_<NAME>` environment variables.

A project made by `combupy startproject` keeps its settings in its settings module,
`<project>/settings.py`, which `[tool.combupy]` names:

```toml
[tool.combupy]
settings_module = "grid.settings"
```

A project needs no settings module: it may write its settings in `[tool.combupy]` instead, such as
`time_zone = "America/Santiago"`. The settings module may also be named by the
`COMBUPY_SETTINGS_MODULE` environment variable, or by the `--settings` option that every command
accepts, which overrides both.

Environment variables override every file, so that secrets stay out of version control, and a
deployment changes what it needs without touching the project: give the database's URL in
`COMBUPY_DATABASE_URL`. A setting that lists modules, such as `MODELS`, takes them separated by
commas in its environment variable.

## The project's root

combupy finds the project from the folder a command runs in: its root is the nearest folder, from
that one upwards, whose `pyproject.toml` has a `[tool.combupy]` table, else the current folder.
Relative folders, such as `DATA_DIR` and `MIGRATIONS_DIR`, start at the root, and the modules that
settings name are imported from it.

## Mistakes in settings

combupy checks every setting it reads, and stops with an error naming the setting and where it was
written: an unknown time zone, a module that can't be imported, an unknown key in
`[tool.combupy]`. A command that uses the database stops when `DATABASE_URL` is not set; the
others run without it. Every such error exits with 2.

## Time zones

combupy stores instants, in UTC. Wherever a user writes a plain date, or a timestamp without a time
zone, it is local to a time zone: `TIME_ZONE`, UTC by default. In data files, a dataset's own
`timezone` field takes its place, so a Chilean dataset's dates can mean days in
`America/Santiago` in a project whose `TIME_ZONE` is another one.

The commands print instants in `TIME_ZONE`, and an instant at the start of a local day as a plain
date.

## The registry's database

`DATABASE_URL` names the PostgreSQL database, version 15 or later, and `REGISTRY_SCHEMA` the schema
of it that holds the registry, `registry` by default. Several projects can share a database, each
in a schema of its own. combupy connects with psycopg, whatever driver the URL names.

combupy keeps a pool of connections to the database in each process, which matters when a server
answers many requests at once. `DATABASE_POOL_SIZE` connections stay open, 5 by default, and
`DATABASE_POOL_MAX_OVERFLOW` more may open while they are all in use, 10 by default. A read that
finds every connection in use waits for one for `DATABASE_POOL_TIMEOUT` seconds, 30 by default,
then fails: the HTTP API answers it with the status 503. A server of several processes opens up to
that many connections in each.

## Time series

`TIMESERIES` turns time series on, `false` by default; its environment variable takes `true` or
`false`, `1` or `0`, `yes` or `no`, or `on` or `off`. They need the `combupy[timeseries]` extra,
and with `TIMESERIES` on, combupy stops, naming it, when it is missing. `combupy migrate` then
creates the `timescaledb` extension and the ticker and series tables (see {doc}`timeseries`).

`TIMESERIES_SCHEMA` names the schema that holds the time series, `timeseries` by default: their
catalog and their data tables. It can be neither `REGISTRY_SCHEMA` nor `public`, since the
registry's migrations compare every table on those schemas with the catalog. Several projects
sharing a database each give it a schema of their own, as they do `REGISTRY_SCHEMA`.

`TIMESERIES_CHUNK_INTERVAL` is the length of time that each chunk of a data table covers, 7 days by
default: a `datetime.timedelta`, or a text such as `7 days`, `12 hours` or `1 day 12 hours`, in
weeks, days, hours and minutes. It applies to the data tables created after it is set; TimescaleDB
keeps the interval each data table was created with.

## The HTTP API

The HTTP API (see {doc}`api`) reads these settings, and needs `combupy[api]`:

- `ROOT_URLCONF` names the module of the routes that the project serves, its `urls.py`:
  `"grid.urls"` in a new project. It has no default, and the web application stops, naming it, when
  it isn't set.
- `DEBUG`, off by default, shows the exception and its traceback in the answer to an unexpected
  error. Turn it on only to develop: in production, the traceback tells any caller about the
  server's code. Its environment variable takes the words that `TIMESERIES`'s does.
- `CORS_ALLOWED_ORIGINS` lists the origins of the web pages that may call the API from a browser,
  such as `["https://dashboard.example.com"]`, each a scheme, a host and an optional port, in lower
  case. It is empty by default, and it never takes `*`. Its environment variable takes them
  separated by commas.
- `API_PAGE_LIMIT` is the number of results that a page of a list holds when the request gives no
  `limit`, 100 by default, and `API_MAX_PAGE_LIMIT` the most that a request may ask for, 1000.
- `API_MAX_POINTS`, the point cap, is the most rows that an answer of points may hold, a million by
  default: a query that reads more is refused before any point is sent.

The numbers are whole numbers above zero, written in digits in their environment variables, but
`DATABASE_POOL_MAX_OVERFLOW` may be zero.

## The catalog's modules

`MODELS` lists the modules that declare the catalog, `["<project>.models"]` in a new project. A
declaration belongs to the catalog when one of them, or a submodule of one that is imported,
defines it at its top level, so a large catalog can be split across modules.

## The project's own commands

A project adds commands to `combupy`, as a Django project adds management commands. A command is a
module that defines a class `Command`, a subclass of `combupy.cli.BaseCommand`, and its name is the
module's last component:

```{code-block} python
:caption: `grid/commands/count_plants.py`

import argparse

from combupy.cli import BaseCommand
from combupy.conf import Settings
from grid.models import PowerPlant


class Command(BaseCommand):
    help = "Count the power plants that exist at an instant."

    def add_arguments(self, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("instant", help="a date or an ISO timestamp")

    def handle(self, args: argparse.Namespace, settings: Settings) -> int | None:
        plants = list(PowerPlant.objects.as_of(args.instant))
        print(f"{len(plants)} power plants")
        return 0
```

List the command's module in `COMMANDS`, and `combupy --help` lists it with the built-in commands:

```python
COMMANDS = ["grid.commands.count_plants"]
```

```console
$ combupy count_plants 2022-01-01
2 power plants
```

- `help` is the line that `combupy --help` shows for the command.
- `add_arguments` adds the command's arguments to its `argparse` parser. Every command accepts
  `--settings` too.
- `handle` runs the command and returns its exit code, None meaning 0. Raise
  `combupy.cli.CommandError(message, exit_code)` to stop with an error message: the exit code is 2,
  a usage error, unless you give 1 for errors in the data.
- Before a command runs, combupy loads the project's models and checks the catalog, unless the
  command sets `requires_models = False`.

A project's command with the name of a built-in command replaces it, except for the built-in
commands that run without reading the project's settings, such as `startproject`.
