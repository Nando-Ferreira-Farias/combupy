"""Publish a docs build into a checkout of the docs branch that GitHub Pages serves.

    python scripts/publish_docs.py --build docs/_build/html --site SITE --docs-version dev

The site holds one folder per docs version, a `switcher.json` that every version's switcher reads,
and a root (`index.html`, `llms.txt`) that leads to the `dev` docs. Publishing replaces the docs
version's folder with the build, lists the docs version in the switcher, and refreshes the root when
the root leads to that docs version. Everything else on the site is left as it is.

The script only changes files: `push-docs.sh` commits and pushes the docs branch around it.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SITE_URL: str = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["urls"][
    "Documentation"
]

ROOT_DOCS_VERSION = "dev"
"""The docs version that the site root leads to."""

ROOT_PAGE = f"""\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>combupy documentation</title>
<meta http-equiv="refresh" content="0; url={ROOT_DOCS_VERSION}/">
<link rel="canonical" href="{SITE_URL}{ROOT_DOCS_VERSION}/">
</head>
<body>
<p>The combupy documentation is at <a href="{ROOT_DOCS_VERSION}/">{ROOT_DOCS_VERSION}/</a>.</p>
</body>
</html>
"""


def publish(build: Path, site: Path, docs_version: str) -> None:
    folder = site / docs_version
    if folder.exists():
        shutil.rmtree(folder)
    shutil.copytree(build, folder)
    list_in_switcher(site / "switcher.json", docs_version)
    if docs_version == ROOT_DOCS_VERSION:
        (site / "index.html").write_text(ROOT_PAGE)
        shutil.copyfile(folder / "llms.txt", site / "llms.txt")
    # GitHub Pages would otherwise run Jekyll, which leaves out folders such as `_static`.
    (site / ".nojekyll").touch()


def list_in_switcher(path: Path, docs_version: str) -> None:
    entries: list[dict[str, Any]] = json.loads(path.read_text()) if path.exists() else []
    if not any(entry["version"] == docs_version for entry in entries):
        entries.append(
            {"name": docs_version, "version": docs_version, "url": f"{SITE_URL}{docs_version}/"}
        )
    path.write_text(json.dumps(entries, indent=2) + "\n")


def docs_version(value: str) -> str:
    """A docs version names a folder at the site root, so it must be a plain folder name."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", value):
        raise argparse.ArgumentTypeError(f"{value!r} is not a docs version, such as dev or 0.1.0")
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--build", type=Path, required=True, help="the built HTML")
    parser.add_argument("--site", type=Path, required=True, help="the docs branch checkout")
    parser.add_argument(
        "--docs-version", type=docs_version, required=True, help="the folder to publish, e.g. dev"
    )
    args = parser.parse_args()
    publish(args.build, args.site, args.docs_version)


if __name__ == "__main__":
    main()
