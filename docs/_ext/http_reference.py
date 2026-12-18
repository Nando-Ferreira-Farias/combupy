"""A Sphinx extension that generates the reference of the HTTP API from its OpenAPI document
(`combupy.web.openapi`), so that the reference can't drift from what a server answers.

The document is the one a new project serves at `/openapi.json`: combupy's built-in routes under
`/api`, with time series on. The extension builds it in process, with no project and no database.

- `{combupy-http-operations}` writes an entry for each operation that its content lists, one per
  line, such as `GET /api/datasets`: the operation's description, its parameters (where each
  goes, its type, and whether it is required or its default, then its description), its request
  body, and its answers, each media type with its schema or its description. An operation the
  document lacks is a warning, and so is one of the document's that no `{combupy-http-operations}`
  of the docs lists.
- `{combupy-http-schemas}` writes an entry for each schema of the document, in the order of their
  names: the schema's description, then each property's name, type, and whether it is required or
  its default, then its description. A schema that isn't an object gives its type instead.

An operation's entry has the id `http-<method>-<path>`, each run of characters but letters and
digits in the path written as one `-`, such as `http-get-api-entities-id`. A schema's has the id
`http-schema-<name>`, in lower case. Each id is a label too, which other pages link to, such as
`` {ref}`http-schema-problem` ``. Descriptions are read as MyST Markdown, as the pages are.
"""

from __future__ import annotations

import json
import re
import tempfile
from collections.abc import Iterable
from functools import cache
from pathlib import Path
from typing import Any

from docutils import nodes
from query_model_reference import type_nodes
from sphinx.application import Sphinx
from sphinx.environment import BuildEnvironment
from sphinx.util import logging
from sphinx.util.docutils import SphinxDirective
from sphinx.util.typing import ExtensionMetadata

import combupy.web
from combupy.conf import Settings, Written
from combupy.registry import setup as setup_registry
from combupy.registry import teardown

logger = logging.getLogger(__name__)

PREFIX = "/api"
"""Where the document's project includes the built-in routes, as a new project does."""


def setup(app: Sphinx) -> ExtensionMetadata:
    app.add_directive("combupy-http-operations", OperationsDirective)
    app.add_directive("combupy-http-schemas", SchemasDirective)
    app.connect("env-purge-doc", purge_listed)
    app.connect("env-merge-info", merge_listed)
    app.connect("env-check-consistency", check_every_operation_listed)
    return {"version": "1", "parallel_read_safe": True, "parallel_write_safe": True}


@cache
def document() -> dict[str, Any]:
    """The OpenAPI document of the built-in routes under `/api`, with time series on."""
    from combupy.web.api import api_routes
    from combupy.web.openapi import openapi_document
    from combupy.web.routing import include

    written = {"TIMESERIES": Written(True, "the docs"), "MODELS": Written([], "the docs")}
    with tempfile.TemporaryDirectory() as root:
        setup_registry(Settings(Path(root), written))
        try:
            return openapi_document([include(PREFIX, api_routes())])
        finally:
            teardown()


def operations() -> dict[str, dict[str, Any]]:
    """The document's operations, by method and path, such as `GET /api/datasets`."""
    return {
        f"{method.upper()} {path}": operation
        for path, item in document()["paths"].items()
        for method, operation in item.items()
    }


def operation_id(name: str) -> str:
    return "http-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def schema_id(name: str) -> str:
    return f"http-schema-{name.lower()}"


def schema_name(reference: str) -> str:
    """The name of the schema that a `$ref` points to."""
    return reference.rsplit("/", 1)[-1]


class HttpDirective(SphinxDirective):
    """A directive that reads the OpenAPI document, so that its page is read again when the web
    application's code changes."""

    def note_dependencies(self) -> None:
        for module in Path(combupy.web.__file__).parent.rglob("*.py"):
            self.env.note_dependency(str(module))

    def warn(self, message: str) -> None:
        self.state.document.reporter.warning(message, line=self.lineno)

    def section(self, entry_id: str, title: str) -> nodes.section:
        """An entry's section, which pages can link to by its id, as to a label."""
        section = nodes.section(ids=[entry_id], names=[entry_id])
        self.state.document.note_explicit_target(section)
        section += nodes.title("", "", nodes.literal(text=title))
        return section

    def description(self, text: str | None) -> list[nodes.Node]:
        return self.parse_text_to_nodes(text) if text else []


class OperationsDirective(HttpDirective):
    """An entry for each operation that the content lists."""

    has_content = True

    def run(self) -> list[nodes.Node]:
        self.note_dependencies()
        known = operations()
        names = [line.strip() for line in self.content if line.strip()]
        listed(self.env).setdefault(self.env.docname, set()).update(names)
        entries: list[nodes.Node] = []
        for name in names:
            if name in known:
                entries.append(self.entry(name, known[name]))
            else:
                self.warn(f"the OpenAPI document has no operation {name}")
        return entries

    def entry(self, name: str, operation: dict[str, Any]) -> nodes.section:
        section = self.section(operation_id(name), name)
        section += self.description(operation.get("description"))
        if parameters := operation.get("parameters"):
            section += nodes.rubric(text="Parameters")
            section += self.parameters(parameters)
        if body := operation.get("requestBody"):
            section += nodes.rubric(text="Request body")
            section += self.contents(body["content"])
        section += nodes.rubric(text="Answers")
        answers = nodes.definition_list()
        for status, answer in operation["responses"].items():
            term = "Any error" if status == "default" else f"{status} {answer['description']}"
            item = nodes.definition_list_item("", nodes.term(text=term))
            definition = nodes.definition()
            if status == "default":
                definition += self.description(answer["description"])
            definition += self.contents(answer.get("content", {}))
            if headers := answer.get("headers"):
                definition += nodes.paragraph(text="With the headers:")
                definition += self.headers(headers)
            item += definition
            answers += item
        section += answers
        return section

    def parameters(self, parameters: Iterable[dict[str, Any]]) -> nodes.definition_list:
        """Each parameter: its name, where it goes, its type, and whether it is required or its
        default, then its description."""
        found = nodes.definition_list()
        for parameter in parameters:
            schema = parameter["schema"]
            term = nodes.term("", "", nodes.literal(text=parameter["name"]))
            term += nodes.Text(f" ({parameter['in']}, ")
            term += type_nodes(schema, schema_id)
            term += nodes.Text(", ")
            term += requirement(parameter["required"], schema)
            term += nodes.Text(")")
            item = nodes.definition_list_item("", term)
            item += nodes.definition("", *self.description(parameter.get("description")))
            found += item
        return found

    def contents(self, content: dict[str, Any]) -> nodes.bullet_list:
        """Each media type of a request body or an answer, with its schema: a link to it, or its
        description."""
        found = nodes.bullet_list()
        for media_type, media in content.items():
            schema = media.get("schema", {})
            paragraph = nodes.paragraph("", "", nodes.literal(text=media_type), nodes.Text(": "))
            if "$ref" in schema:
                paragraph += type_nodes(schema, schema_id)
                found += nodes.list_item("", paragraph)
            else:
                found += nodes.list_item(
                    "", paragraph, *self.description(schema.get("description"))
                )
        return found

    def headers(self, headers: dict[str, Any]) -> nodes.definition_list:
        found = nodes.definition_list()
        for name, header in headers.items():
            item = nodes.definition_list_item("", nodes.term("", "", nodes.literal(text=name)))
            item += nodes.definition("", *self.description(header.get("description")))
            found += item
        return found


def requirement(required: bool, schema: dict[str, Any]) -> list[nodes.Node]:
    """`required`, `default ...` or `optional`."""
    if required:
        return [nodes.Text("required")]
    if "default" in schema:
        return [nodes.Text("default "), nodes.literal(text=json.dumps(schema["default"]))]
    return [nodes.Text("optional")]


class SchemasDirective(HttpDirective):
    """An entry for each schema of the document."""

    def run(self) -> list[nodes.Node]:
        self.note_dependencies()
        schemas = document()["components"]["schemas"]
        return [self.entry(name, schemas[name]) for name in sorted(schemas)]

    def entry(self, name: str, schema: dict[str, Any]) -> nodes.section:
        section = self.section(schema_id(name), name)
        section += self.description(schema.get("description"))
        properties = schema.get("properties")
        if properties is None:
            type_only = {key: value for key, value in schema.items() if key != "description"}
            section += nodes.paragraph(
                "", "", nodes.strong(text="Type: "), *type_nodes(type_only, schema_id)
            )
            return section
        required = set(schema.get("required", ()))
        fields = nodes.definition_list()
        for field, field_schema in properties.items():
            term = nodes.term("", "", nodes.literal(text=field), nodes.Text(" ("))
            term += type_nodes(field_schema, schema_id)
            term += nodes.Text(", ")
            term += requirement(field in required, field_schema)
            term += nodes.Text(")")
            item = nodes.definition_list_item("", term)
            item += nodes.definition("", *self.description(field_schema.get("description")))
            fields += item
        section += fields
        return section


def listed(env: BuildEnvironment) -> dict[str, set[str]]:
    """The operations that the pages' `{combupy-http-operations}` list, by page."""
    if not hasattr(env, "combupy_http_listed"):
        env.combupy_http_listed = {}  # type: ignore[attr-defined]
    found: dict[str, set[str]] = env.combupy_http_listed  # type: ignore[attr-defined]
    return found


def purge_listed(app: Sphinx, env: BuildEnvironment, docname: str) -> None:
    listed(env).pop(docname, None)


def merge_listed(
    app: Sphinx, env: BuildEnvironment, docnames: set[str], other: BuildEnvironment
) -> None:
    listed(env).update(listed(other))


def check_every_operation_listed(app: Sphinx, env: BuildEnvironment) -> None:
    every = set().union(*listed(env).values())
    for name in operations():
        if name not in every:
            logger.warning(f"the HTTP reference leaves out the operation {name}")
