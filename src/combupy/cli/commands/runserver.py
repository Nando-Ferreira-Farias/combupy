"""`combupy runserver [HOST:PORT]`: serve the project for development, reloading when its code
changes.

The command serves the project's ASGI application, the `application` of its `asgi.py` (the module
`asgi` beside the ROOT_URLCONF module, as `startproject` writes them), with uvicorn at HOST:PORT
(default `127.0.0.1:8000`, which only this machine reaches; `0.0.0.0:8000` serves every network
interface), so that it serves what a production server of `asgi.py` does, edits included. It
first prints the address it serves and the URL of the OpenAPI document:

```text
Serving the project at http://127.0.0.1:8000/
OpenAPI document: http://127.0.0.1:8000/openapi.json
```

uvicorn then logs to the standard error, and each request to the standard output. When a Python
file changes in one of the project's packages (the folders at its root with an `__init__.py`, such
as the one `startproject` writes), the server starts again on the changed code, reading the
settings anew. An error in the code is logged, and the server starts again once a change fixes it.
Ctrl+C stops it.

The server is for development: it reloads, and serves from one process. In production, serve the
project's `asgi.py` with uvicorn or another ASGI server, or its `wsgi.py` with gunicorn or another
WSGI server.

It needs `combupy[api]`. Without it, without an `asgi.py`, with an address that isn't HOST:PORT,
or with one it can't serve at, such as an address in use, it exits 2.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import re
import sys
from pathlib import Path

from combupy.cli.base import BaseCommand, CommandError
from combupy.conf import ENV_PREFIX, SETTINGS_MODULE, Settings
from combupy.extras import missing_packages, needs
from combupy.web import API_PACKAGES

DEFAULT_ADDRESS = "127.0.0.1:8000"

SERVER_PACKAGES = {"uvicorn": "uvicorn", **API_PACKAGES}
"""The packages of `combupy[api]` that the development server needs, by module, with their
names: uvicorn, and the application's."""


class Command(BaseCommand):
    help = "Serve the project's web application for development, reloading when its code changes."
    requires_models = False

    def add_arguments(self, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "address",
            metavar="HOST:PORT",
            nargs="?",
            default=DEFAULT_ADDRESS,
            help=f"the address to serve at (default: {DEFAULT_ADDRESS})",
        )

    def handle(self, args: argparse.Namespace, settings: Settings) -> int | None:
        host, port = parse_address(args.address)
        check_server_installed()
        application = asgi_module(settings)
        import uvicorn

        from combupy.web.application import OPENAPI_PATH

        # The process that serves, which uvicorn's reloader starts, finds the settings itself, as
        # `asgi.py` does. It inherits the environment, which is how --settings reaches it.
        if (module := getattr(args, "settings", None)) is not None:
            os.environ[ENV_PREFIX + SETTINGS_MODULE] = module
        url = f"http://{host}:{port}"
        # Flushed now: uvicorn's lines follow, and a piped standard output would hold these back.
        print(f"Serving the project at {url}/", flush=True)
        print(f"OpenAPI document: {url}{OPENAPI_PATH}", flush=True)
        try:
            uvicorn.run(
                f"{application}:application",
                host=host,
                port=port,
                reload=True,
                reload_dirs=[str(folder) for folder in watched_folders(settings.root)],
                app_dir=str(settings.root),
            )
        except SystemExit:  # With reload on, uvicorn exits only when it can't bind the address.
            raise CommandError(f"cannot serve at {host}:{port} (uvicorn says why above)") from None
        return 0


def parse_address(address: str) -> tuple[str, int]:
    """The host and the port of `address`, which is `HOST:PORT`."""
    match = re.fullmatch(r"([^:]+):([0-9]{1,5})", address)
    if match is None or not 0 < int(match[2]) < 2**16:
        raise CommandError(
            f"{address!r} is not an address to serve at: give HOST:PORT, such as {DEFAULT_ADDRESS}"
        )
    return match[1], int(match[2])


def asgi_module(settings: Settings) -> str:
    """The module of the project's ASGI application: `asgi`, beside the ROOT_URLCONF module, as
    `startproject` writes them. Raises CommandError if the project has none."""
    urlconf = settings.ROOT_URLCONF
    if urlconf is None:
        raise CommandError(
            "ROOT_URLCONF is not set, so runserver can't find the project's asgi.py beside it:"
            " set ROOT_URLCONF in the settings module, as startproject does"
        )
    package, _, _ = urlconf.rpartition(".")
    module = f"{package}.asgi" if package else "asgi"
    if str(settings.root) not in sys.path:
        sys.path.insert(0, str(settings.root))
    try:
        found = importlib.util.find_spec(module) is not None
    except ImportError:
        found = False
    if not found:
        raise CommandError(
            f"runserver serves the application of {module}, which the project lacks: write"
            f" {module.replace('.', '/')}.py as startproject does"
        )
    return module


def watched_folders(root: Path) -> list[Path]:
    """The folders where a change to a Python file reloads the server: the project's packages, or
    its root when it has none.

    Not the whole root, which often holds the project's virtual environment: uvicorn's reloader
    would look at every Python file in it a few times a second.
    """
    packages = [folder for folder in sorted(root.iterdir()) if (folder / "__init__.py").is_file()]
    return packages or [root]


def check_server_installed() -> None:
    """Raise CommandError unless the packages the development server needs are installed."""
    if missing := missing_packages(SERVER_PACKAGES):
        raise CommandError(needs("the development server", missing, "combupy[api]"))
