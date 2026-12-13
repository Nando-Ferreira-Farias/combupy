"""Publish a docs build into a checkout of the docs branch that GitHub Pages serves.

    python scripts/publish_docs.py --build docs/_build/html --site SITE --docs-version dev

The site holds one folder per docs version: `dev` from main, and one per feature release, such as
`0.1`, which its patch releases replace. Publishing replaces the docs version's folder with the
build, then brings the rest of the site in line with the folders it holds:

- `stable` becomes a copy of the newest release;
- `switcher.json`, which every version's switcher reads, lists dev, then the releases from the
  newest, whose entry leads to `stable` and is the preferred one;
- the root (`index.html`, `llms.txt`) leads to `stable`, or to `dev` before the first release.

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

DEV = "dev"
"""The folder of the docs built from main."""

STABLE = "stable"
"""The folder that holds a copy of the newest release's docs."""

RELEASE = re.compile(r"\d+\.\d+")
"""A release's docs version is its feature release, such as 0.1: patch releases share its folder."""


def publish(build: Path, site: Path, docs_version: str) -> None:
    replace_folder(site / docs_version, build)
    if releases := newest_first(site):
        # A real copy, not a symlink: GitHub Pages doesn't follow symlinks in the branch it serves.
        replace_folder(site / STABLE, site / releases[0])
    write_switcher(site, releases)
    write_root(site, STABLE if releases else DEV)
    # GitHub Pages would otherwise run Jekyll, which leaves out folders such as `_static`.
    (site / ".nojekyll").touch()


def replace_folder(folder: Path, source: Path) -> None:
    if folder.exists():
        shutil.rmtree(folder)
    shutil.copytree(source, folder)


def newest_first(site: Path) -> list[str]:
    """The docs versions of the releases published to the site, the newest first."""
    releases = [path.name for path in site.iterdir() if RELEASE.fullmatch(path.name)]
    return sorted(releases, key=lambda release: tuple(map(int, release.split("."))), reverse=True)


def write_switcher(site: Path, releases: list[str]) -> None:
    """List dev, then the releases from the newest, whose entry leads to the stable docs."""
    entries: list[dict[str, Any]] = []
    if (site / DEV).is_dir():
        entries.append({"name": DEV, "version": DEV, "url": f"{SITE_URL}{DEV}/"})
    for release in releases:
        if release == releases[0]:
            entries.append(
                {
                    "name": f"{release} ({STABLE})",
                    "version": release,
                    "url": f"{SITE_URL}{STABLE}/",
                    "preferred": True,
                }
            )
        else:
            entries.append({"name": release, "version": release, "url": f"{SITE_URL}{release}/"})
    (site / "switcher.json").write_text(json.dumps(entries, indent=2) + "\n")


def write_root(site: Path, root_docs_version: str) -> None:
    """Lead the site root, and the `llms.txt` agents look for there, to a docs version."""
    (site / "index.html").write_text(f"""\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>combupy documentation</title>
<meta http-equiv="refresh" content="0; url={root_docs_version}/">
<link rel="canonical" href="{SITE_URL}{root_docs_version}/">
</head>
<body>
<p>The combupy documentation is at <a href="{root_docs_version}/">{root_docs_version}/</a>.</p>
</body>
</html>
""")
    shutil.copyfile(site / root_docs_version / "llms.txt", site / "llms.txt")


def docs_version(value: str) -> str:
    """A docs version names a folder at the site root: dev, or a feature release."""
    if value != DEV and not RELEASE.fullmatch(value):
        raise argparse.ArgumentTypeError(
            f"{value!r} is not a docs version: dev, or a feature release such as 0.1"
        )
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--build", type=Path, required=True, help="the built HTML")
    parser.add_argument("--site", type=Path, required=True, help="the docs branch checkout")
    parser.add_argument(
        "--docs-version",
        type=docs_version,
        required=True,
        help="dev, or a feature release such as 0.1",
    )
    args = parser.parse_args()
    publish(args.build, args.site, args.docs_version)


if __name__ == "__main__":
    main()
