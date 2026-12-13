"""Catalog rows in migrations: the operations migration files call, and how autogenerate finds them.

A migration holds the catalog's rows as well as its tables (spec story 25). `makemigrations` finds
the rows that differ between the catalog and the database with `compare_catalog`, an Alembic
autogenerate plugin, and writes them as operations such as::

    op.create_entity_type("region", name="Region", parent="admin_area")

Migration files are frozen once written, so these operations' names and arguments are permanent:
add new ones, never change them. They take codes and names, never ids.

To add a kind of catalog row (hierarchies, hierarchy rules, codes): add create, alter and drop
operations like the entity type ones, and compare the rows in `compare_catalog`. Operations run
in this order: entity types, then hierarchies, rules and codes, each kind's creates before its
changes and drops; a downgrade runs them backwards.

The plugin also compares the exclusion constraints of existing tables (`compare_exclusions`),
which Alembic's autogenerate sees only in the tables it creates.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa
from alembic.autogenerate import renderers
from alembic.autogenerate.api import AutogenContext
from alembic.ddl.postgresql import CreateExcludeConstraintOp
from alembic.operations import MigrateOperation, Operations
from alembic.operations.ops import DropConstraintOp, ModifyTableOps, UpgradeOps
from alembic.runtime.plugins import Plugin
from alembic.util import DispatchPriority, PriorityDispatchResult
from sqlalchemy.dialects.postgresql import ExcludeConstraint

from combupy.catalog import Catalog

PLUGIN = "combupy.catalog"
"""The name of the autogenerate plugin, which the migration environment enables."""

_entity_type = sa.table(
    "entity_type",
    sa.column("id", sa.Integer),
    sa.column("code", sa.Text),
    sa.column("name", sa.Text),
    sa.column("parent_id", sa.Integer),
    sa.column("is_abstract", sa.Boolean),
)


@dataclass(frozen=True)
class EntityTypeRow:
    """An entity type's catalog row, with its parent type by code."""

    code: str
    name: str
    parent: str | None
    abstract: bool

    def arguments(self) -> str:
        parts = [repr(self.code), f"name={self.name!r}"]
        if self.parent is not None:
            parts.append(f"parent={self.parent!r}")
        if self.abstract:
            parts.append("abstract=True")
        return ", ".join(parts)


def _type_id(code: str | None) -> sa.ScalarSelect[Any] | None:
    if code is None:
        return None
    return sa.select(_entity_type.c.id).where(_entity_type.c.code == code).scalar_subquery()


@Operations.register_operation("create_entity_type")
class CreateEntityTypeOp(MigrateOperation):
    """Add an entity type to the catalog."""

    def __init__(self, row: EntityTypeRow) -> None:
        self.row = row

    @classmethod
    def create_entity_type(
        cls,
        operations: Operations,
        code: str,
        *,
        name: str,
        parent: str | None = None,
        abstract: bool = False,
    ) -> None:
        operations.invoke(cls(EntityTypeRow(code, name, parent, abstract)))

    def reverse(self) -> DropEntityTypeOp:
        return DropEntityTypeOp(self.row)

    def to_diff_tuple(self) -> tuple[Any, ...]:
        return ("add entity type", self.row.code)


@Operations.register_operation("alter_entity_type")
class AlterEntityTypeOp(MigrateOperation):
    """Change an entity type's name, parent type or abstractness."""

    def __init__(self, row: EntityTypeRow, existing: EntityTypeRow | None = None) -> None:
        self.row = row
        self.existing = existing

    @classmethod
    def alter_entity_type(
        cls,
        operations: Operations,
        code: str,
        *,
        name: str,
        parent: str | None = None,
        abstract: bool = False,
    ) -> None:
        operations.invoke(cls(EntityTypeRow(code, name, parent, abstract)))

    def reverse(self) -> AlterEntityTypeOp:
        assert self.existing is not None
        return AlterEntityTypeOp(self.existing, self.row)

    def to_diff_tuple(self) -> tuple[Any, ...]:
        return ("change entity type", self.row.code)


@Operations.register_operation("drop_entity_type")
class DropEntityTypeOp(MigrateOperation):
    """Remove an entity type from the catalog."""

    def __init__(self, row: EntityTypeRow) -> None:
        self.row = row

    @classmethod
    def drop_entity_type(cls, operations: Operations, code: str) -> None:
        operations.invoke(cls(EntityTypeRow(code, code, None, False)))

    def reverse(self) -> CreateEntityTypeOp:
        return CreateEntityTypeOp(self.row)

    def to_diff_tuple(self) -> tuple[Any, ...]:
        return ("remove entity type", self.row.code)


@Operations.implementation_for(CreateEntityTypeOp)
def _create_entity_type(operations: Operations, operation: CreateEntityTypeOp) -> None:
    row = operation.row
    operations.execute(
        sa.insert(_entity_type).values(
            code=row.code, name=row.name, parent_id=_type_id(row.parent), is_abstract=row.abstract
        )
    )


@Operations.implementation_for(AlterEntityTypeOp)
def _alter_entity_type(operations: Operations, operation: AlterEntityTypeOp) -> None:
    row = operation.row
    operations.execute(
        sa.update(_entity_type)
        .where(_entity_type.c.code == row.code)
        .values(name=row.name, parent_id=_type_id(row.parent), is_abstract=row.abstract)
    )


@Operations.implementation_for(DropEntityTypeOp)
def _drop_entity_type(operations: Operations, operation: DropEntityTypeOp) -> None:
    operations.execute(sa.delete(_entity_type).where(_entity_type.c.code == operation.row.code))


@renderers.dispatch_for(CreateEntityTypeOp)
def _render_create_entity_type(context: AutogenContext, operation: CreateEntityTypeOp) -> str:
    return f"op.create_entity_type({operation.row.arguments()})"


@renderers.dispatch_for(AlterEntityTypeOp)
def _render_alter_entity_type(context: AutogenContext, operation: AlterEntityTypeOp) -> str:
    return f"op.alter_entity_type({operation.row.arguments()})"


@renderers.dispatch_for(DropEntityTypeOp)
def _render_drop_entity_type(context: AutogenContext, operation: DropEntityTypeOp) -> str:
    return f"op.drop_entity_type({operation.row.code!r})"


def compare_catalog(
    context: AutogenContext, upgrade_ops: UpgradeOps, schemas: Sequence[str | None]
) -> PriorityDispatchResult:
    """Add the operations that bring the database's catalog rows in line with the catalog."""
    assert context.connection is not None
    assert context.metadata is not None
    catalog: Catalog = context.metadata.info["catalog"]  # type: ignore[union-attr]
    upgrade_ops.ops.extend(_entity_type_ops(context.connection, catalog))
    return PriorityDispatchResult.CONTINUE


def _entity_type_ops(connection: sa.Connection, catalog: Catalog) -> list[MigrateOperation]:
    parent = _entity_type.alias("parent")
    query = (
        sa.select(
            _entity_type.c.code,
            _entity_type.c.name,
            parent.c.code.label("parent"),
            _entity_type.c.is_abstract,
        )
        .select_from(_entity_type.outerjoin(parent, parent.c.id == _entity_type.c.parent_id))
        .order_by(_entity_type.c.id)
    )
    existing = {row.code: EntityTypeRow(*row) for row in connection.execute(query)}
    wanted = {
        info.code: EntityTypeRow(info.code, info.name, info.parent, info.abstract)
        for info in catalog.entity_types.values()
    }
    creates: list[MigrateOperation] = [
        CreateEntityTypeOp(row) for code, row in wanted.items() if code not in existing
    ]
    alters: list[MigrateOperation] = [
        AlterEntityTypeOp(row, existing[code])
        for code, row in wanted.items()
        if code in existing and existing[code] != row
    ]
    drops: list[MigrateOperation] = [
        DropEntityTypeOp(row)
        for code, row in _children_first(existing).items()
        if code not in wanted
    ]
    return creates + alters + drops


def _children_first(rows: dict[str, EntityTypeRow]) -> dict[str, EntityTypeRow]:
    """`rows` ordered so that each type comes before its parent type."""
    ordered: dict[str, EntityTypeRow] = {}

    def visit(code: str) -> None:
        if code in ordered:
            return
        for row in rows.values():
            if row.parent == code:
                visit(row.code)
        ordered[code] = rows[code]

    for code in rows:
        visit(code)
    return ordered


type Exclusion = tuple[str, tuple[tuple[str, str], ...]]
"""An exclusion constraint's index method, and its (column, operator) pairs in order."""


def compare_exclusions(
    context: AutogenContext,
    modify_table_ops: ModifyTableOps,
    schema: str | None,
    table_name: str,
    connection_table: sa.Table | None,
    metadata_table: sa.Table | None,
) -> PriorityDispatchResult:
    """Add the operations that bring an existing table's exclusion constraints in line with the
    metadata's: a drop for each one the metadata lacks or defines otherwise, then a create for
    each one the table lacks or defines otherwise."""
    if connection_table is None or metadata_table is None:
        return PriorityDispatchResult.CONTINUE
    assert context.connection is not None
    wanted = {
        str(constraint.name): constraint
        for constraint in metadata_table.constraints
        if isinstance(constraint, ExcludeConstraint)
    }
    existing = _exclusions(context.connection, schema, table_name)
    for name, (using, elements) in existing.items():
        if name not in wanted or _exclusion(wanted[name]) != (using, elements):
            stored = CreateExcludeConstraintOp(
                name, table_name, list(elements), schema=schema, using=using
            ).to_constraint()
            modify_table_ops.ops.append(DropConstraintOp.from_constraint(stored))
    for name, constraint in wanted.items():
        if existing.get(name) != _exclusion(constraint):
            modify_table_ops.ops.append(CreateExcludeConstraintOp.from_constraint(constraint))
    return PriorityDispatchResult.CONTINUE


def _exclusion(constraint: ExcludeConstraint) -> Exclusion:
    elements = tuple(
        (column.name, constraint.operators[column.name]) for column in constraint.columns
    )
    return str(constraint.using), elements


_EXCLUDE = re.compile(r"EXCLUDE USING (\w+) \((.*)\)")


def _exclusions(
    connection: sa.Connection, schema: str | None, table_name: str
) -> dict[str, Exclusion]:
    """The exclusion constraints of a table in the database that combupy can read, by name."""
    query = sa.text(
        "SELECT c.conname, pg_get_constraintdef(c.oid) FROM pg_constraint c"
        " JOIN pg_class t ON t.oid = c.conrelid JOIN pg_namespace n ON n.oid = t.relnamespace"
        " WHERE c.contype = 'x' AND t.relname = :table"
        " AND n.nspname = coalesce(:schema, current_schema())"
    )
    exclusions = {}
    for name, definition in connection.execute(query, {"table": table_name, "schema": schema}):
        match = _EXCLUDE.fullmatch(definition)
        if match is None:
            continue  # A predicate or an expression: not one of combupy's constraints.
        using, elements = match.groups()
        pairs = [element.rsplit(" WITH ", 1) for element in elements.split(", ")]
        exclusions[name] = using, tuple((column.strip('"'), operator) for column, operator in pairs)
    return exclusions


def setup(plugin: Plugin) -> None:
    """Register the plugin's comparators (Alembic calls it once per process)."""
    plugin.add_autogenerate_comparator(compare_catalog, "schema", priority=DispatchPriority.LAST)
    plugin.add_autogenerate_comparator(compare_exclusions, "table")


setup(Plugin(PLUGIN))
