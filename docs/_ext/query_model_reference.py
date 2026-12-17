"""A Sphinx extension that generates the reference of the query model's JSON shape from the model
(`combupy.timeseries.query_model`), so that the reference can't drift from it.

- `{combupy-query-model}` writes an entry for each object and type of the query's JSON Schema
  (`Query.model_json_schema()`), in the order its content lists their names, one per line: the
  object's docstring, then each field's JSON name, JSON type, whether it is required or its
  default, and its docstring. A type's entry gives its JSON type and its docstring. An entry's id
  is `query-model-<name>`, in lower case. A name the schema lacks, or one of the schema's objects
  or types that the content leaves out, is a warning.
- `{combupy-query-short-forms}` writes a table of the short forms of an operation that its
  content lists, one JSON value per line, each with the object form the query model reads it as.
  A short form the model refuses is a warning.
- `{combupy-query-schema}` writes the JSON Schema itself.

Docstrings are read as MyST Markdown, as the pages are.
"""

from __future__ import annotations

import inspect
import json
from collections.abc import Callable
from typing import Any

from docutils import nodes
from pydantic import BaseModel, ValidationError
from sphinx.application import Sphinx
from sphinx.pycode import ModuleAnalyzer
from sphinx.util.docutils import SphinxDirective
from sphinx.util.typing import ExtensionMetadata

from combupy.timeseries import query_model
from combupy.timeseries.query_model import Query

SHORT_FORM_DIMENSION = "dimension"
"""The dimension that a short form is read for, in a query of its own."""


def setup(app: Sphinx) -> ExtensionMetadata:
    app.add_directive("combupy-query-model", QueryModelDirective)
    app.add_directive("combupy-query-short-forms", ShortFormsDirective)
    app.add_directive("combupy-query-schema", SchemaDirective)
    return {"version": "1", "parallel_read_safe": True, "parallel_write_safe": True}


def schema() -> dict[str, Any]:
    """The query model's JSON Schema."""
    return Query.model_json_schema()


def definitions() -> dict[str, dict[str, Any]]:
    """The objects and types of the JSON Schema, the query itself first, by name."""
    found = schema()
    return {"Query": found, **found["$defs"]}


def entry_id(name: str) -> str:
    return f"query-model-{name.lower()}"


class QueryModelDirective(SphinxDirective):
    """An entry for each object and type of the query model's JSON Schema."""

    has_content = True

    def run(self) -> list[nodes.Node]:
        if query_model.__file__:
            self.env.note_dependency(query_model.__file__)
        known = definitions()
        names = [line.strip() for line in self.content if line.strip()]
        for name in names:
            if name not in known:
                self.warn(f"the query model's JSON Schema has no {name}")
        for name in known:
            if name not in names:
                self.warn(f"the query model reference leaves out {name}")
        docs = attribute_docs()
        return [self.entry(name, known[name], docs) for name in names if name in known]

    def warn(self, message: str) -> None:
        self.state.document.reporter.warning(message, line=self.lineno)

    def entry(
        self, name: str, definition: dict[str, Any], docs: dict[tuple[str, str], str]
    ) -> nodes.section:
        section = nodes.section(ids=[entry_id(name)])
        section += nodes.title("", "", nodes.literal(text=name))
        model = getattr(query_model, name, None)
        if isinstance(model, type) and issubclass(model, BaseModel):
            section += self.parse_text_to_nodes(inspect.cleandoc(model.__doc__ or ""))
            section += self.fields(model, definition, docs)
            return section
        if doc := docs.get(("", name)):
            section += self.parse_text_to_nodes(doc)
        section += nodes.paragraph("", "", nodes.strong(text="Type: "), *type_nodes(definition))
        return section

    def fields(
        self,
        model: type[BaseModel],
        definition: dict[str, Any],
        docs: dict[tuple[str, str], str],
    ) -> nodes.definition_list:
        """Each field of `model`: its JSON name, type and default, then its docstring."""
        properties = definition["properties"]
        required = set(definition.get("required", ()))
        found = nodes.definition_list()
        for attribute, field in model.model_fields.items():
            name = field.alias or attribute
            term = nodes.term("", "", nodes.literal(text=name), nodes.Text(" ("))
            term += type_nodes(properties[name])
            term += nodes.Text(", required)" if name in required else ", ")
            if name not in required:
                default = field.get_default(call_default_factory=True)
                term += [nodes.Text("default "), nodes.literal(text=json.dumps(default))]
                term += nodes.Text(")")
            item = nodes.definition_list_item("", term)
            doc = field_doc(model, attribute, docs)
            item += nodes.definition("", *self.parse_text_to_nodes(doc))
            found += item
        return found


def attribute_docs() -> dict[tuple[str, str], str]:
    """The docstrings of the query model module's attributes, by class (empty for the module)
    and attribute name."""
    found = ModuleAnalyzer.for_module(query_model.__name__).find_attr_docs()
    return {key: inspect.cleandoc("\n".join(lines)) for key, lines in found.items()}


def field_doc(model: type[BaseModel], attribute: str, docs: dict[tuple[str, str], str]) -> str:
    """The docstring of a field of `model`, from the class that declares it."""
    for owner in model.__mro__:
        if (doc := docs.get((owner.__name__, attribute))) is not None:
            return doc
    return ""


def type_nodes(node: dict[str, Any], link: Callable[[str], str] = entry_id) -> list[nodes.Node]:
    """The JSON type that a node of the JSON Schema describes, in words, with a link to the entry
    of each object or type it names, whose id `link` gives from its name."""
    if ref := node.get("$ref"):
        name = ref.rsplit("/", 1)[-1]
        return [nodes.reference("", "", nodes.literal(text=name), internal=True, refid=link(name))]
    if options := node.get("anyOf") or node.get("oneOf"):
        return joined([type_nodes(option, link) for option in options])
    if "const" in node:
        return [nodes.literal(text=json.dumps(node["const"]))]
    if "enum" in node:
        literals: list[list[nodes.Node]] = [
            [nodes.literal(text=json.dumps(value))] for value in node["enum"]
        ]
        return [nodes.Text("one of "), *joined(literals)]
    match node.get("type"):
        case "array":
            return [nodes.Text("array of "), *type_nodes(node["items"], link)]
        case "object" if "additionalProperties" in node:
            return [nodes.Text("object of "), *type_nodes(node["additionalProperties"], link)]
        case str(json_type):
            return [nodes.Text(json_type)]
    return [nodes.Text("any value")]


def joined(parts: list[list[nodes.Node]]) -> list[nodes.Node]:
    """`a`, `a or b`, or `a, b or c`."""
    found: list[nodes.Node] = []
    for i, part in enumerate(parts):
        if i:
            found.append(nodes.Text(" or " if i == len(parts) - 1 else ", "))
        found += part
    return found


class ShortFormsDirective(SphinxDirective):
    """A table of short forms of an operation, each with the object form the model reads it as."""

    has_content = True

    def run(self) -> list[nodes.Node]:
        if query_model.__file__:
            self.env.note_dependency(query_model.__file__)
        rows = [("Written", "Read as")]
        for line in self.content:
            if not line.strip():
                continue
            try:
                rows.append((line.strip(), json.dumps(object_form(json.loads(line)))))
            except (ValidationError, ValueError) as error:
                self.state.document.reporter.warning(
                    f"the query model refuses the short form {line.strip()}: {error}",
                    line=self.lineno,
                )
        return [table(rows)]


def object_form(short: object) -> dict[str, Any]:
    """The object form of the operation `short`, as the query model reads it."""
    query = Query.model_validate({"ticker": "T", "dimensions": {SHORT_FORM_DIMENSION: short}})
    operation = query.dimensions[SHORT_FORM_DIMENSION]
    return operation.model_dump(mode="json", exclude_defaults=True)


def table(rows: list[tuple[str, str]]) -> nodes.table:
    """A table of literals, whose first row is its header."""
    group = nodes.tgroup(cols=2)
    group += [nodes.colspec(colwidth=1) for _ in range(2)]
    head, body = nodes.thead(), nodes.tbody()
    head += row_node(rows[0], literal=False)
    for row in rows[1:]:
        body += row_node(row, literal=True)
    group += [head, body]
    return nodes.table("", group)


def row_node(cells: tuple[str, str], *, literal: bool) -> nodes.row:
    row = nodes.row()
    for cell in cells:
        content = nodes.literal(text=cell) if literal else nodes.Text(cell)
        row += nodes.entry("", nodes.paragraph("", "", content))
    return row


class SchemaDirective(SphinxDirective):
    """The query model's JSON Schema."""

    def run(self) -> list[nodes.Node]:
        if query_model.__file__:
            self.env.note_dependency(query_model.__file__)
        text = json.dumps(schema(), indent=2, ensure_ascii=False)
        return [nodes.literal_block(text=text, language="json")]
