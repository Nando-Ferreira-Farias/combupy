"""Building a project's web application, which its `asgi.py` and `wsgi.py` do: it needs
`combupy[api]`, and the module of the project's routes.
"""

from __future__ import annotations

import sys
from collections.abc import Callable

import pytest

from combupy.conf import SettingsError
from combupy.web import get_asgi_application, get_wsgi_application
from tests.support import Project

BUILDERS = [get_asgi_application, get_wsgi_application]


@pytest.mark.parametrize("build", BUILDERS)
@pytest.mark.parametrize(
    ("hidden", "missing"),
    [
        (["starlette"], "Starlette, which is"),
        (["a2wsgi"], "a2wsgi, which is"),
        (["starlette", "a2wsgi", "pydantic"], "Starlette, a2wsgi and Pydantic, which are"),
    ],
)
def test_building_the_application_without_combupy_api_says_to_install_it(
    demo: Project,
    monkeypatch: pytest.MonkeyPatch,
    build: Callable[[], object],
    hidden: list[str],
    missing: str,
) -> None:
    for module in hidden:
        monkeypatch.setitem(sys.modules, module, None)  # As if it weren't installed.

    with pytest.raises(SettingsError) as raised:
        build()

    assert str(raised.value) == (
        f"the web application needs {missing} missing: install combupy[api]"
    )


@pytest.mark.parametrize("build", BUILDERS)
def test_building_the_application_needs_the_module_of_the_project_s_routes(
    demo: Project, monkeypatch: pytest.MonkeyPatch, build: Callable[[], object]
) -> None:
    demo.write("demo/settings.py", 'MODELS = ["demo.models"]\n')

    with pytest.raises(SettingsError) as raised:
        build()

    assert str(raised.value) == (
        "ROOT_URLCONF is not set, so the web application has no routes. Set ROOT_URLCONF in the"
        " settings module to the module of the project's routes, such as grid.urls."
    )


def test_building_the_application_says_when_the_module_of_its_routes_cannot_be_imported(
    demo: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COMBUPY_ROOT_URLCONF", "demo.routes")

    with pytest.raises(SettingsError) as raised:
        get_asgi_application()

    assert str(raised.value) == (
        "ROOT_URLCONF (from COMBUPY_ROOT_URLCONF): cannot import 'demo.routes' (No module named"
        " 'demo.routes')"
    )
