"""The wheel and sdist that `uv build` makes, as PyPI reads them: their metadata is combupy's page
on PyPI.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tarfile
import zipfile
from email.message import Message
from email.parser import Parser
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
DOCS_URL = "https://nando-ferreira-farias.github.io/combupy/"
SOURCE_URL = "https://github.com/Nando-Ferreira-Farias/combupy"
ISSUES_URL = "https://github.com/Nando-Ferreira-Farias/combupy/issues"


@pytest.fixture(scope="module")
def dist(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The wheel and sdist built from this checkout, as the release workflow builds them."""
    uv = os.environ.get("UV") or shutil.which("uv")
    assert uv, "building combupy needs uv"
    out = tmp_path_factory.mktemp("dist")
    result = subprocess.run(
        [uv, "build", "--offline", f"--out-dir={out}", str(REPO)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return out


def wheel_metadata(dist: Path) -> str:
    [wheel] = dist.glob("*.whl")
    with zipfile.ZipFile(wheel) as archive:
        [name] = [name for name in archive.namelist() if name.endswith(".dist-info/METADATA")]
        return archive.read(name).decode()


def sdist_metadata(dist: Path) -> str:
    [sdist] = dist.glob("*.tar.gz")
    with tarfile.open(sdist) as archive:
        # The sdist's own metadata, at the top of its one folder.
        [name] = [name for name in archive.getnames() if re.fullmatch(r"[^/]+/PKG-INFO", name)]
        file = archive.extractfile(name)
        assert file is not None
        return file.read().decode()


@pytest.fixture(params=["wheel", "sdist"])
def metadata(request: pytest.FixtureRequest, dist: Path) -> Message:
    read = wheel_metadata if request.param == "wheel" else sdist_metadata
    return Parser().parsestr(read(dist))


def page(metadata: Message) -> str:
    """The text PyPI renders as the project's page."""
    return str(metadata.get_payload())


def markdown_links(text: str) -> list[str]:
    """The targets of the inline links and images, and of the link reference definitions."""
    inline = re.findall(r"\]\(([^)\s]+)", text)
    definitions = re.findall(r"^ {0,3}\[[^\]]+\]:\s*(\S+)", text, flags=re.MULTILINE)
    return inline + definitions


def test_the_pypi_page_links_to_the_documentation_source_and_issues(metadata: Message) -> None:
    links = markdown_links(page(metadata))

    for url in [DOCS_URL, SOURCE_URL, ISSUES_URL]:
        assert url in links


def test_the_pypi_page_is_the_readme_in_markdown(metadata: Message) -> None:
    assert metadata["Description-Content-Type"] == "text/markdown"
    assert page(metadata).strip() == (REPO / "README.md").read_text().strip()


def test_every_link_on_the_pypi_page_is_absolute(metadata: Message) -> None:
    """PyPI shows the page away from the repository, where a relative link leads nowhere."""
    links = markdown_links(page(metadata))

    assert links
    for link in links:
        assert link.startswith("https://"), link


def test_the_project_links_lead_to_the_documentation_source_and_issues(metadata: Message) -> None:
    assert metadata.get_all("Project-URL") == [
        f"Documentation, {DOCS_URL}",
        f"Source, {SOURCE_URL}",
        f"Issues, {ISSUES_URL}",
    ]


def test_combupy_needs_python_3_12_and_is_mit_licensed(metadata: Message) -> None:
    assert metadata["Requires-Python"] == ">=3.12"
    assert metadata["License-Expression"] == "MIT"
    assert metadata.get_all("License-File") == ["LICENSE"]
