"""The documentation site: the Sphinx build, and the publish step that puts a build on the docs
branch GitHub Pages serves.

The site holds one folder per docs version (`dev/` from main), a `switcher.json` that every page's
version switcher reads, and a root that leads to the docs.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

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


def test_the_site_root_leads_to_the_dev_docs(site: Path) -> None:
    root_page = (site / "index.html").read_text()

    assert '<meta http-equiv="refresh" content="0; url=dev/">' in root_page
    assert (site / "llms.txt").read_text() == (site / "dev" / "llms.txt").read_text()


def test_github_pages_serves_the_site_without_jekyll(site: Path) -> None:
    """Jekyll would leave out the folders whose names start with `_`, such as `_static`."""
    assert (site / ".nojekyll").is_file()


def test_republishing_dev_replaces_its_folder_and_keeps_the_other_docs_versions(
    site: Path, dev_build: Path
) -> None:
    release = {"name": "0.1.0", "version": "0.1.0", "url": f"{SITE_URL}0.1.0/"}
    (site / "0.1.0").mkdir()
    (site / "0.1.0" / "index.html").write_text("The 0.1.0 docs")
    switcher = site / "switcher.json"
    switcher.write_text(json.dumps([*json.loads(switcher.read_text()), release]))
    (site / "dev" / "gone.html").write_text("A page that main no longer has")

    result = publish(dev_build, site, "dev")

    assert result.returncode == 0, result.stderr
    assert not (site / "dev" / "gone.html").exists()
    assert (site / "dev" / "index.html").is_file()
    assert (site / "0.1.0" / "index.html").read_text() == "The 0.1.0 docs"
    assert json.loads(switcher.read_text()) == [
        {"name": "dev", "version": "dev", "url": f"{SITE_URL}dev/"},
        release,
    ]


@pytest.mark.parametrize("docs_version", ["", ".", "..", "../elsewhere", "dev/nested", ".git"])
def test_a_docs_version_that_is_not_a_plain_folder_name_is_refused(
    tmp_path: Path, dev_build: Path, docs_version: str
) -> None:
    site = tmp_path / "site"
    site.mkdir()
    (site / "kept.txt").write_text("kept")

    result = publish(dev_build, site, docs_version)

    assert result.returncode == 2
    assert "docs version" in result.stderr
    assert [path.name for path in tmp_path.rglob("*")] == ["site", "kept.txt"]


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
