"""The documentation site: the Sphinx build, and the publish step that puts a build on the docs
branch GitHub Pages serves.

The site holds one folder per docs version (`dev/` from main, `0.1/` for a release), a `stable/`
copy of the newest release, a `switcher.json` that every page's version switcher reads, and a root
that leads to the docs.
"""

from __future__ import annotations

import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
from collections.abc import Iterator
from html import unescape
from pathlib import Path
from typing import Any

import pytest

from combupy.cli.app import builtin_command_modules, command_name
from combupy.conf import SETTINGS, SETTINGS_MODULE, Settings, Written
from combupy.registry import setup, teardown
from combupy.timeseries import Query
from combupy.web.api import api_routes
from combupy.web.openapi import openapi_document
from combupy.web.routing import include

REPO = Path(__file__).resolve().parents[1]
SITE_URL = "https://nando-ferreira-farias.github.io/combupy/"


@pytest.fixture(scope="session")
def dev_build(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The docs built from this checkout as the `dev` docs version, warnings as errors."""
    out = tmp_path_factory.mktemp("docs")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "sphinx",
            "--builder=html",
            "--fail-on-warning",
            "--quiet",
            f"--doctree-dir={out / 'doctrees'}",
            str(REPO / "docs"),
            str(out / "html"),
        ],
        env={**os.environ, "DOCS_VERSION": "dev"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return out / "html"


def publish(build: Path, site: Path, docs_version: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(REPO / "scripts" / "publish_docs.py"),
            f"--build={build}",
            f"--site={site}",
            f"--docs-version={docs_version}",
        ],
        capture_output=True,
        text=True,
        check=False,
    )


def html_pages(folder: Path) -> list[Path]:
    """The pages of a docs version, leaving out the theme's files in `_static`."""
    return sorted(
        page for page in folder.rglob("*.html") if "_static" not in page.relative_to(folder).parts
    )


def release_build(tmp_path: Path, docs_version: str) -> Path:
    """A stand-in for the HTML build of a release's docs, which tells its docs version apart."""
    build = tmp_path / f"build-{docs_version}"
    build.mkdir()
    (build / "index.html").write_text(f"The {docs_version} docs")
    (build / "llms.txt").write_text(f"# combupy {docs_version}\n")
    return build


@pytest.fixture
def site(tmp_path: Path, dev_build: Path) -> Path:
    """A docs branch that had nothing on it, after the dev build was published to it."""
    site = tmp_path / "site"
    site.mkdir()
    result = publish(dev_build, site, "dev")
    assert result.returncode == 0, result.stderr
    return site


def test_the_switcher_lists_dev_at_its_folder_on_the_site(site: Path) -> None:
    switcher = json.loads((site / "switcher.json").read_text())

    assert switcher == [{"name": "dev", "version": "dev", "url": f"{SITE_URL}dev/"}]


def test_every_dev_page_renders_a_switcher_that_reads_the_site_switcher_as_dev(
    site: Path,
) -> None:
    pages = html_pages(site / "dev")

    assert pages
    for page in pages:
        html = page.read_text()
        assert 'class="version-switcher__button' in html, page
        assert f"theme_switcher_json_url = '{SITE_URL}switcher.json'" in html, page
        assert "theme_switcher_version_match = 'dev'" in html, page


MAIN_PAGES = [
    "index.html",
    "tutorial/index.html",
    "topics/index.html",
    "howto/index.html",
    "reference/index.html",
    "releases/index.html",
]
"""The home page and the index pages of the five parts, laid out as Django's docs are."""


def markdown_links(text: str) -> list[str]:
    return re.findall(r"\[[^\]]*\]\(([^)\s]+)\)", text)


def test_llms_txt_links_to_the_main_pages_of_the_dev_docs(site: Path) -> None:
    llms_txt = (site / "dev" / "llms.txt").read_text()

    assert llms_txt.startswith("# combupy\n")
    links = markdown_links(llms_txt)
    for page in MAIN_PAGES:
        assert f"{SITE_URL}dev/{page}" in links
    for link in links:
        assert link.startswith(f"{SITE_URL}dev/"), link
        assert (site / "dev" / link.removeprefix(f"{SITE_URL}dev/")).is_file(), link


TIME_SERIES_PAGES = [
    "tutorial/timeseries.html",
    "topics/timeseries.html",
    "topics/queries.html",
    "howto/load-forecasts.html",
    "howto/record-revisions.html",
    "howto/add-a-dimension.html",
    "howto/share-a-data-table.html",
    "reference/ticker-files.html",
    "reference/query-model.html",
    "releases/0.2.html",
]
"""The pages that 0.2 adds, for time series."""


def test_llms_txt_links_to_the_time_series_pages(site: Path) -> None:
    links = markdown_links((site / "dev" / "llms.txt").read_text())

    for page in TIME_SERIES_PAGES:
        assert f"{SITE_URL}dev/{page}" in links


HTTP_API_PAGES = [
    "tutorial/api.html",
    "topics/api.html",
    "howto/add-the-server-files.html",
    "howto/deploy.html",
    "reference/http.html",
    "releases/0.3.html",
]
"""The pages that 0.3 adds, for the HTTP API."""


def test_llms_txt_links_to_the_http_api_pages(site: Path) -> None:
    links = markdown_links((site / "dev" / "llms.txt").read_text())

    for page in HTTP_API_PAGES:
        assert f"{SITE_URL}dev/{page}" in links


def test_the_0_3_release_notes_link_every_page_that_0_3_adds(dev_build: Path) -> None:
    html = (dev_build / "releases" / "0.3.html").read_text()

    linked = {
        posixpath.normpath(posixpath.join("releases", link))
        for link in re.findall(r'<a class="reference internal" href="([^"#]+)', html)
    }
    for page in HTTP_API_PAGES:
        if page != "releases/0.3.html":
            assert page in linked, page


def test_the_command_reference_has_an_entry_for_every_command(dev_build: Path) -> None:
    """The entries are generated from the command registry, so a new command gets one."""
    page = (dev_build / "reference" / "commands.html").read_text()

    commands = [command_name(module) for module in builtin_command_modules()]
    assert "apply" in commands
    for name in commands:
        assert f'id="command-{name}"' in page, name


def test_the_settings_reference_has_an_entry_for_every_setting(dev_build: Path) -> None:
    """The entries are generated from the settings table, so a new setting gets one."""
    page = (dev_build / "reference" / "settings.html").read_text()

    names = [setting.name for setting in SETTINGS]
    assert "DATABASE_URL" in names
    for name in [*names, SETTINGS_MODULE]:
        assert f'id="setting-{name.lower().replace("_", "-")}"' in page, name
        assert f"COMBUPY_{name}" in page, name


def page_text(html: str) -> str:
    """What a reader sees of `html`: its text, without tags, on one line."""
    return " ".join(unescape(re.sub(r"<[^>]+>", "", html)).split())


def query_model_sections(build: Path) -> dict[str, str]:
    """The text of each section of the query model reference up to the next one, by its id."""
    html = (build / "reference" / "query-model.html").read_text()
    parts = re.split(r'<section id="([a-z-]+)">', html)
    return {name: page_text(text) for name, text in zip(parts[1::2], parts[2::2], strict=True)}


def test_the_query_model_reference_has_an_entry_for_every_object_and_field_of_the_query_model(
    dev_build: Path,
) -> None:
    """The entries are generated from the query model, so a new object or field gets one."""
    sections = query_model_sections(dev_build)

    schema = Query.model_json_schema()
    objects = {"Query": schema, **schema["$defs"]}
    assert {"Query", "Filter", "Under", "Resample"} <= objects.keys()
    for name, definition in objects.items():
        entry = sections[f"query-model-{name.lower()}"]
        for field in definition.get("properties", {}):
            assert f"{field} (" in entry, (name, field)
    assert "from (string or null, default null)" in sections["query-model-query"]
    assert (
        "filter (DimensionValue or DimensionValueList, required)" in sections["query-model-filter"]
    )


@pytest.fixture
def built_in_routes_document(tmp_path: Path) -> Iterator[dict[str, Any]]:
    """The OpenAPI document of combupy's built-in routes, time series included, under `/api`, as a
    new project serves them."""
    setup(
        Settings(tmp_path, {"TIMESERIES": Written(True, "tests"), "MODELS": Written([], "tests")})
    )
    try:
        yield openapi_document([include("/api", api_routes())])
    finally:
        teardown()


def http_reference_entries(build: Path) -> dict[str, str]:
    """The text of each entry of the HTTP reference, an operation's or a schema's, by its title,
    such as `GET /api/datasets` or `Dataset`."""
    html = (build / "reference" / "http.html").read_text()
    parts = re.split(r'<section id="http-[a-z0-9-]+">', html)[1:]
    entries = {}
    for part in parts:
        text = page_text(part)
        title = text.split("#", 1)[0].strip()  # The title's permalink is a `#`.
        entries[title] = text
    return entries


def test_the_http_reference_has_an_entry_for_every_operation_of_the_openapi_document(
    dev_build: Path, built_in_routes_document: dict[str, Any]
) -> None:
    """The entries are generated from the OpenAPI document, so a new route or parameter gets
    one."""
    entries = http_reference_entries(dev_build)

    operations = [
        (method.upper(), path, operation)
        for path, item in built_in_routes_document["paths"].items()
        for method, operation in item.items()
    ]
    assert ("POST", "/api/tickers/{code}/values") in [(m, p) for m, p, _ in operations]
    for method, path, operation in operations:
        entry = entries[f"{method} {path}"]
        for parameter in operation.get("parameters", []):
            assert f"{parameter['name']} (" in entry, (method, path, parameter["name"])
    assert "from (query, string, optional)" in entries["POST /api/tickers/{code}/values"]
    assert "QueryBody" in entries["POST /api/tickers/{code}/values"]
    assert "text/csv" in entries["GET /api/series/{id}/points"]


def test_the_http_reference_has_an_entry_for_every_schema_of_the_openapi_document(
    dev_build: Path, built_in_routes_document: dict[str, Any]
) -> None:
    entries = http_reference_entries(dev_build)

    schemas = built_in_routes_document["components"]["schemas"]
    assert {"Entity", "Points", "Problem", "QueryBody"} <= schemas.keys()
    for name, schema in schemas.items():
        entry = entries[name]
        for field in schema.get("properties", {}):
            assert f"{field} (" in entry, (name, field)
    assert "errors (array of ProblemItem, required)" in entries["Problem"]


@pytest.mark.parametrize(
    ("written", "read_as"),
    [
        ('"diesel"', '{"filter": ["diesel"]}'),
        ("23234", '{"filter": [23234]}'),
        ('"keep"', '{"keep": {}}'),
        ('["keep"]', '{"filter": ["keep"]}'),
        ('{"keep": {"exclude": "diesel"}}', '{"keep": {"exclude": ["diesel"]}}'),
    ],
)
def test_the_query_model_reference_shows_the_object_form_of_each_short_form(
    dev_build: Path, written: str, read_as: str
) -> None:
    """The model holds only the object forms: the reference shows what the query model reads
    each short form as."""
    sections = query_model_sections(dev_build)

    assert f"{written} {read_as}" in sections["short-forms"]


def test_the_site_root_leads_to_the_dev_docs(site: Path) -> None:
    root_page = (site / "index.html").read_text()

    assert '<meta http-equiv="refresh" content="0; url=dev/">' in root_page
    assert (site / "llms.txt").read_text() == (site / "dev" / "llms.txt").read_text()


def test_github_pages_serves_the_site_without_jekyll(site: Path) -> None:
    """Jekyll would leave out the folders whose names start with `_`, such as `_static`."""
    assert (site / ".nojekyll").is_file()


def test_republishing_dev_replaces_its_folder_and_keeps_the_other_docs_versions(
    site: Path, dev_build: Path, tmp_path: Path
) -> None:
    assert publish(release_build(tmp_path, "0.1"), site, "0.1").returncode == 0
    switcher = (site / "switcher.json").read_text()
    (site / "dev" / "gone.html").write_text("A page that main no longer has")

    result = publish(dev_build, site, "dev")

    assert result.returncode == 0, result.stderr
    assert not (site / "dev" / "gone.html").exists()
    assert (site / "dev" / "index.html").is_file()
    assert (site / "0.1" / "index.html").read_text() == "The 0.1 docs"
    assert (site / "stable" / "index.html").read_text() == "The 0.1 docs"
    assert (site / "switcher.json").read_text() == switcher


@pytest.mark.parametrize(
    "docs_version",
    [
        *["", ".", "..", "../elsewhere", "dev/nested", ".git"],
        # The publish step writes `stable` itself, and a patch release goes in its feature
        # release's folder.
        *["stable", "0.1.0", "v0.1", "main"],
    ],
)
def test_a_docs_version_other_than_dev_or_a_feature_release_is_refused(
    tmp_path: Path, dev_build: Path, docs_version: str
) -> None:
    site = tmp_path / "site"
    site.mkdir()
    (site / "kept.txt").write_text("kept")

    result = publish(dev_build, site, docs_version)

    assert result.returncode == 2
    assert "docs version" in result.stderr
    assert [path.name for path in tmp_path.rglob("*")] == ["site", "kept.txt"]


def test_publishing_the_first_release_makes_a_copy_of_it_the_stable_docs(
    site: Path, tmp_path: Path
) -> None:
    result = publish(release_build(tmp_path, "0.1"), site, "0.1")

    assert result.returncode == 0, result.stderr
    assert (site / "0.1" / "index.html").read_text() == "The 0.1 docs"
    # GitHub Pages doesn't follow symlinks in the branch it serves.
    assert not (site / "stable").is_symlink()
    assert (site / "stable" / "index.html").read_text() == "The 0.1 docs"


def test_the_switcher_lists_the_first_release_after_dev_as_the_preferred_stable_docs(
    site: Path, tmp_path: Path
) -> None:
    """`preferred` is the version that the warning banner sends readers of other versions to."""
    result = publish(release_build(tmp_path, "0.1"), site, "0.1")

    assert result.returncode == 0, result.stderr
    assert json.loads((site / "switcher.json").read_text()) == [
        {"name": "dev", "version": "dev", "url": f"{SITE_URL}dev/"},
        {"name": "0.1 (stable)", "version": "0.1", "url": f"{SITE_URL}stable/", "preferred": True},
    ]


def test_once_released_the_site_root_leads_to_the_stable_docs_even_after_dev_is_republished(
    site: Path, dev_build: Path, tmp_path: Path
) -> None:
    released = publish(release_build(tmp_path, "0.1"), site, "0.1")
    republished = publish(dev_build, site, "dev")

    for result in (released, republished):
        assert result.returncode == 0, result.stderr
    root_page = (site / "index.html").read_text()
    assert '<meta http-equiv="refresh" content="0; url=stable/">' in root_page
    assert (site / "llms.txt").read_text() == "# combupy 0.1\n"


def test_the_newest_release_is_the_stable_docs_whatever_order_releases_are_published_in(
    site: Path, tmp_path: Path
) -> None:
    """0.9 is published last, as a patch release of an older feature release would be."""
    for release in ["0.2", "0.10", "0.9"]:
        result = publish(release_build(tmp_path, release), site, release)
        assert result.returncode == 0, result.stderr

    assert (site / "stable" / "index.html").read_text() == "The 0.10 docs"
    assert (site / "llms.txt").read_text() == "# combupy 0.10\n"
    assert json.loads((site / "switcher.json").read_text()) == [
        {"name": "dev", "version": "dev", "url": f"{SITE_URL}dev/"},
        {
            "name": "0.10 (stable)",
            "version": "0.10",
            "url": f"{SITE_URL}stable/",
            "preferred": True,
        },
        {"name": "0.9", "version": "0.9", "url": f"{SITE_URL}0.9/"},
        {"name": "0.2", "version": "0.2", "url": f"{SITE_URL}0.2/"},
    ]


def push_docs(remote: Path, build: Path, docs_version: str) -> subprocess.CompletedProcess[str]:
    """Run the CI's publish step against a local remote, with a git identity and no host config."""
    identity = {
        f"GIT_{role}_{field}": value
        for role in ("AUTHOR", "COMMITTER")
        for field, value in (("NAME", "CI"), ("EMAIL", "ci@example.com"))
    }
    return subprocess.run(
        ["bash", str(REPO / "scripts" / "push-docs.sh"), str(remote), str(build), docs_version],
        env={**os.environ, **identity, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"},
        capture_output=True,
        text=True,
        check=False,
    )


def gh_pages(remote: Path, *git_args: str) -> list[str]:
    result = subprocess.run(
        ["git", f"--git-dir={remote}", *git_args, "gh-pages"],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.split()


def test_pushing_the_dev_docs_starts_the_gh_pages_branch_then_adds_to_it(
    tmp_path: Path, dev_build: Path
) -> None:
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--quiet", "--bare", str(remote)], check=True)
    later_build = tmp_path / "later-build"
    shutil.copytree(dev_build, later_build)
    (later_build / "new-page.html").write_text("A page added on main")

    first = push_docs(remote, dev_build, "dev")
    second = push_docs(remote, later_build, "dev")
    unchanged = push_docs(remote, later_build, "dev")

    for result in (first, second, unchanged):
        assert result.returncode == 0, result.stderr
    files = gh_pages(remote, "ls-tree", "-r", "--name-only")
    for file in [".nojekyll", "index.html", "llms.txt", "switcher.json", "dev/index.html"]:
        assert file in files
    assert "dev/new-page.html" in files
    assert gh_pages(remote, "rev-list", "--count") == ["2"]
