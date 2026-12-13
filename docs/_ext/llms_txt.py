"""A Sphinx extension that writes `llms.txt` (https://llmstxt.org) at the root of an HTML build.

`llms.txt` leads a coding agent to the documentation's main pages. It is laid out from the root
toctree:

- its title is the project name, and its summary is the root page's `description` front matter;
- each page in the root toctree is a part of the docs, and gets a section that links the part's
  page and every page under it, in toctree order;
- a page's `description` front matter becomes its link's note.

Links are absolute when `html_baseurl` is set, so that the file can be read on its own.
"""

from __future__ import annotations

from pathlib import Path

from sphinx.application import Sphinx
from sphinx.util.typing import ExtensionMetadata


def setup(app: Sphinx) -> ExtensionMetadata:
    app.connect("build-finished", write_llms_txt)
    return {"version": "1", "parallel_read_safe": True, "parallel_write_safe": True}


def write_llms_txt(app: Sphinx, exception: BaseException | None) -> None:
    if exception is not None or app.builder.format != "html":
        return
    env = app.env
    root = app.config.root_doc

    def title(docname: str) -> str:
        return str(env.titles[docname].astext())

    def url(docname: str) -> str:
        return str(app.config.html_baseurl) + app.builder.get_target_uri(docname)

    def link(docname: str) -> str:
        description = env.metadata[docname].get("description")
        return f"- [{title(docname)}]({url(docname)})" + (f": {description}" if description else "")

    def pages_under(docname: str) -> list[str]:
        pages = [docname]
        for child in env.toctree_includes.get(docname, []):
            pages += pages_under(child)
        return pages

    lines = [f"# {app.config.project}", ""]
    if summary := env.metadata[root].get("description"):
        lines += [f"> {summary}", ""]
    lines.append(
        f"The documentation of {app.config.project} {app.config.release} starts at its"
        f" [home page]({url(root)})."
    )
    for part in env.toctree_includes.get(root, []):
        lines += ["", f"## {title(part)}", ""]
        lines += [link(page) for page in pages_under(part)]
    (Path(app.outdir) / "llms.txt").write_text("\n".join(lines) + "\n")
