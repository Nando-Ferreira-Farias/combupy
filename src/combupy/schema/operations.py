"""Catalog rows in migrations: the operations migration files call, and how autogenerate finds them.

A migration holds the catalog's rows as well as its tables (spec story 25). `makemigrations` finds
the rows that differ between the catalog and the database with `compare_catalog`, an Alembic
autogenerate plugin, and writes them as operations such as::

    op.create_entity_type("region", name="Region", parent="admin_area")

Migration files are frozen once written, so these operations' names and arguments are permanent:
add new ones, never change them. They take codes and names, never ids.

To add a kind of catalog row: add create, alter and drop operations like the entity type ones,
and compare the rows in `compare_catalog`. Operations run in this order: the creates and changes
of entity types, then of hierarchies, then of hierarchy rules, then of codes; then the drops in
the reverse order, so that a row goes before the rows it names. A downgrade runs them backwards.

Codes live in their code table, which the migration creates before it inserts them::

    op.create_code("technology", "solar", name="Solar PV")

A code table that leaves the catalog is dropped with its codes, so its codes get no operations.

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


type Changes = tuple[list[MigrateOperation], list[MigrateOperation]]
"""A kind of catalog row's operations: its creates and changes, and its drops."""


def compare_catalog(
    context: AutogenContext, upgrade_ops: UpgradeOps, schemas: Sequence[str | None]
) -> PriorityDispatchResult:
    """Add the operations that bring the database's catalog rows in line with the catalog."""
    assert context.connection is not None
    assert context.metadata is not None
    catalog: Catalog = context.metadata.info["catalog"]  # type: ignore[union-attr]
    kinds = [
        _entity_type_ops(context.connection, catalog),
        _hierarchy_ops(context.connection, catalog),
        _hierarchy_rule_ops(context.connection, catalog),
        _code_ops(context.connection, catalog),
    ]
    for creates, _ in kinds:
        upgrade_ops.ops.extend(creates)
    for _, drops in reversed(kinds):
        upgrade_ops.ops.extend(drops)
    return PriorityDispatchResult.CONTINUE


def _entity_type_ops(connection: sa.Connection, catalog: Catalog) -> Changes:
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
    return creates + alters, drops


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


_hierarchy = sa.table(
    "hierarchy",
    sa.column("id", sa.Integer),
    sa.column("code", sa.Text),
    sa.column("name", sa.Text),
    sa.column("description", sa.Text),
)

_hierarchy_rule = sa.table(
    "hierarchy_rule",
    sa.column("id", sa.Integer),
    sa.column("hierarchy_id", sa.Integer),
    sa.column("parent_type_id", sa.Integer),
    sa.column("child_type_id", sa.Integer),
)


@dataclass(frozen=True)
class HierarchyRow:
    """A hierarchy's catalog row."""

    code: str
    name: str
    description: str

    def arguments(self) -> str:
        parts = [repr(self.code), f"name={self.name!r}"]
        if self.description:
            parts.append(f"description={self.description!r}")
        return ", ".join(parts)


@Operations.register_operation("create_hierarchy")
class CreateHierarchyOp(MigrateOperation):
    """Add a hierarchy to the catalog."""

    def __init__(self, row: HierarchyRow) -> None:
        self.row = row

    @classmethod
    def create_hierarchy(
        cls, operations: Operations, code: str, *, name: str, description: str = ""
    ) -> None:
        operations.invoke(cls(HierarchyRow(code, name, description)))

    def reverse(self) -> DropHierarchyOp:
        return DropHierarchyOp(self.row)

    def to_diff_tuple(self) -> tuple[Any, ...]:
        return ("add hierarchy", self.row.code)


@Operations.register_operation("alter_hierarchy")
class AlterHierarchyOp(MigrateOperation):
    """Change a hierarchy's name or description."""

    def __init__(self, row: HierarchyRow, existing: HierarchyRow | None = None) -> None:
        self.row = row
        self.existing = existing

    @classmethod
    def alter_hierarchy(
        cls, operations: Operations, code: str, *, name: str, description: str = ""
    ) -> None:
        operations.invoke(cls(HierarchyRow(code, name, description)))

    def reverse(self) -> AlterHierarchyOp:
        assert self.existing is not None
        return AlterHierarchyOp(self.existing, self.row)

    def to_diff_tuple(self) -> tuple[Any, ...]:
        return ("change hierarchy", self.row.code)


@Operations.register_operation("drop_hierarchy")
class DropHierarchyOp(MigrateOperation):
    """Remove a hierarchy from the catalog."""

    def __init__(self, row: HierarchyRow) -> None:
        self.row = row

    @classmethod
    def drop_hierarchy(cls, operations: Operations, code: str) -> None:
        operations.invoke(cls(HierarchyRow(code, code, "")))

    def reverse(self) -> CreateHierarchyOp:
        return CreateHierarchyOp(self.row)

    def to_diff_tuple(self) -> tuple[Any, ...]:
        return ("remove hierarchy", self.row.code)


@Operations.implementation_for(CreateHierarchyOp)
def _create_hierarchy(operations: Operations, operation: CreateHierarchyOp) -> None:
    row = operation.row
    operations.execute(
        sa.insert(_hierarchy).values(code=row.code, name=row.name, description=row.description)
    )


@Operations.implementation_for(AlterHierarchyOp)
def _alter_hierarchy(operations: Operations, operation: AlterHierarchyOp) -> None:
    row = operation.row
    operations.execute(
        sa.update(_hierarchy)
        .where(_hierarchy.c.code == row.code)
        .values(name=row.name, description=row.description)
    )


@Operations.implementation_for(DropHierarchyOp)
def _drop_hierarchy(operations: Operations, operation: DropHierarchyOp) -> None:
    operations.execute(sa.delete(_hierarchy).where(_hierarchy.c.code == operation.row.code))


@renderers.dispatch_for(CreateHierarchyOp)
def _render_create_hierarchy(context: AutogenContext, operation: CreateHierarchyOp) -> str:
    return f"op.create_hierarchy({operation.row.arguments()})"


@renderers.dispatch_for(AlterHierarchyOp)
def _render_alter_hierarchy(context: AutogenContext, operation: AlterHierarchyOp) -> str:
    return f"op.alter_hierarchy({operation.row.arguments()})"


@renderers.dispatch_for(DropHierarchyOp)
def _render_drop_hierarchy(context: AutogenContext, operation: DropHierarchyOp) -> str:
    return f"op.drop_hierarchy({operation.row.code!r})"


def _hierarchy_ops(connection: sa.Connection, catalog: Catalog) -> Changes:
    query = sa.select(_hierarchy.c.code, _hierarchy.c.name, _hierarchy.c.description).order_by(
        _hierarchy.c.id
    )
    existing = {row.code: HierarchyRow(*row) for row in connection.execute(query)}
    wanted = {
        info.code: HierarchyRow(info.code, info.name, info.description)
        for info in catalog.hierarchies.values()
    }
    creates: list[MigrateOperation] = [
        CreateHierarchyOp(row) for code, row in wanted.items() if code not in existing
    ]
    alters: list[MigrateOperation] = [
        AlterHierarchyOp(row, existing[code])
        for code, row in wanted.items()
        if code in existing and existing[code] != row
    ]
    drops: list[MigrateOperation] = [
        DropHierarchyOp(row) for code, row in existing.items() if code not in wanted
    ]
    return creates + alters, drops


@dataclass(frozen=True)
class HierarchyRuleRow:
    """A hierarchy rule's catalog row, by codes. No parent type: a root rule."""

    hierarchy: str
    parent: str | None
    child: str

    def arguments(self) -> str:
        parts = [repr(self.hierarchy)]
        if self.parent is not None:
            parts.append(f"parent={self.parent!r}")
        parts.append(f"child={self.child!r}")
        return ", ".join(parts)

    def __str__(self) -> str:
        if self.parent is None:
            return f"{self.hierarchy}: {self.child} as a root"
        return f"{self.hierarchy}: {self.child} under {self.parent}"


@Operations.register_operation("create_hierarchy_rule")
class CreateHierarchyRuleOp(MigrateOperation):
    """Add a rule to a hierarchy: a (parent type, child type) pair, no parent type for a root."""

    def __init__(self, row: HierarchyRuleRow) -> None:
        self.row = row

    @classmethod
    def create_hierarchy_rule(
        cls, operations: Operations, hierarchy: str, *, child: str, parent: str | None = None
    ) -> None:
        operations.invoke(cls(HierarchyRuleRow(hierarchy, parent, child)))

    def reverse(self) -> DropHierarchyRuleOp:
        return DropHierarchyRuleOp(self.row)

    def to_diff_tuple(self) -> tuple[Any, ...]:
        return ("add hierarchy rule", str(self.row))


@Operations.register_operation("drop_hierarchy_rule")
class DropHierarchyRuleOp(MigrateOperation):
    """Remove a rule from a hierarchy."""

    def __init__(self, row: HierarchyRuleRow) -> None:
        self.row = row

    @classmethod
    def drop_hierarchy_rule(
        cls, operations: Operations, hierarchy: str, *, child: str, parent: str | None = None
    ) -> None:
        operations.invoke(cls(HierarchyRuleRow(hierarchy, parent, child)))

    def reverse(self) -> CreateHierarchyRuleOp:
        return CreateHierarchyRuleOp(self.row)

    def to_diff_tuple(self) -> tuple[Any, ...]:
        return ("remove hierarchy rule", str(self.row))


def _hierarchy_id(code: str) -> sa.ScalarSelect[Any]:
    return sa.select(_hierarchy.c.id).where(_hierarchy.c.code == code).scalar_subquery()


@Operations.implementation_for(CreateHierarchyRuleOp)
def _create_hierarchy_rule(operations: Operations, operation: CreateHierarchyRuleOp) -> None:
    row = operation.row
    operations.execute(
        sa.insert(_hierarchy_rule).values(
            hierarchy_id=_hierarchy_id(row.hierarchy),
            parent_type_id=_type_id(row.parent),
            child_type_id=_type_id(row.child),
        )
    )


@Operations.implementation_for(DropHierarchyRuleOp)
def _drop_hierarchy_rule(operations: Operations, operation: DropHierarchyRuleOp) -> None:
    row = operation.row
    rule = _hierarchy_rule.c
    parent = (
        rule.parent_type_id.is_(None)
        if row.parent is None
        else (rule.parent_type_id == _type_id(row.parent))
    )
    operations.execute(
        sa.delete(_hierarchy_rule).where(
            rule.hierarchy_id == _hierarchy_id(row.hierarchy),
            parent,
            rule.child_type_id == _type_id(row.child),
        )
    )


@renderers.dispatch_for(CreateHierarchyRuleOp)
def _render_create_hierarchy_rule(context: AutogenContext, operation: CreateHierarchyRuleOp) -> str:
    return f"op.create_hierarchy_rule({operation.row.arguments()})"


@renderers.dispatch_for(DropHierarchyRuleOp)
def _render_drop_hierarchy_rule(context: AutogenContext, operation: DropHierarchyRuleOp) -> str:
    return f"op.drop_hierarchy_rule({operation.row.arguments()})"


def _hierarchy_rule_ops(connection: sa.Connection, catalog: Catalog) -> Changes:
    parent = _entity_type.alias("parent")
    child = _entity_type.alias("child")
    query = (
        sa.select(_hierarchy.c.code, parent.c.code, child.c.code)
        .select_from(
            _hierarchy_rule.join(_hierarchy, _hierarchy.c.id == _hierarchy_rule.c.hierarchy_id)
            .outerjoin(parent, parent.c.id == _hierarchy_rule.c.parent_type_id)
            .join(child, child.c.id == _hierarchy_rule.c.child_type_id)
        )
        .order_by(_hierarchy_rule.c.id)
    )
    existing = [HierarchyRuleRow(*row) for row in connection.execute(query)]
    wanted = [
        HierarchyRuleRow(rule.hierarchy, rule.parent, rule.child)
        for info in catalog.hierarchies.values()
        for rule in info.rules
    ]
    creates: list[MigrateOperation] = [
        CreateHierarchyRuleOp(row) for row in wanted if row not in existing
    ]
    drops: list[MigrateOperation] = [
        DropHierarchyRuleOp(row) for row in existing if row not in wanted
    ]
    return creates, drops


@dataclass(frozen=True)
class CodeRow:
    """A code's row in its code table."""

    table: str
    code: str
    name: str

    def arguments(self) -> str:
        return f"{self.table!r}, {self.code!r}, name={self.name!r}"

    def __str__(self) -> str:
        return f"{self.table}: {self.code}"


def _code_table(table: str) -> sa.TableClause:
    return sa.table(
        table, sa.column("id", sa.Integer), sa.column("code", sa.Text), sa.column("name", sa.Text)
    )


@Operations.register_operation("create_code")
class CreateCodeOp(MigrateOperation):
    """Add a code to a code table."""

    def __init__(self, row: CodeRow) -> None:
        self.row = row

    @classmethod
    def create_code(cls, operations: Operations, table: str, code: str, *, name: str) -> None:
        operations.invoke(cls(CodeRow(table, code, name)))

    def reverse(self) -> DropCodeOp:
        return DropCodeOp(self.row)

    def to_diff_tuple(self) -> tuple[Any, ...]:
        return ("add code", str(self.row))


@Operations.register_operation("alter_code")
class AlterCodeOp(MigrateOperation):
    """Change the name of a code."""

    def __init__(self, row: CodeRow, existing: CodeRow | None = None) -> None:
        self.row = row
        self.existing = existing

    @classmethod
    def alter_code(cls, operations: Operations, table: str, code: str, *, name: str) -> None:
        operations.invoke(cls(CodeRow(table, code, name)))

    def reverse(self) -> AlterCodeOp:
        assert self.existing is not None
        return AlterCodeOp(self.existing, self.row)

    def to_diff_tuple(self) -> tuple[Any, ...]:
        return ("change code", str(self.row))


@Operations.register_operation("drop_code")
class DropCodeOp(MigrateOperation):
    """Remove a code from a code table."""

    def __init__(self, row: CodeRow) -> None:
        self.row = row

    @classmethod
    def drop_code(cls, operations: Operations, table: str, code: str) -> None:
        operations.invoke(cls(CodeRow(table, code, code)))

    def reverse(self) -> CreateCodeOp:
        return CreateCodeOp(self.row)

    def to_diff_tuple(self) -> tuple[Any, ...]:
        return ("remove code", str(self.row))


@Operations.implementation_for(CreateCodeOp)
def _create_code(operations: Operations, operation: CreateCodeOp) -> None:
    row = operation.row
    operations.execute(sa.insert(_code_table(row.table)).values(code=row.code, name=row.name))


@Operations.implementation_for(AlterCodeOp)
def _alter_code(operations: Operations, operation: AlterCodeOp) -> None:
    row = operation.row
    codes = _code_table(row.table)
    operations.execute(sa.update(codes).where(codes.c.code == row.code).values(name=row.name))


@Operations.implementation_for(DropCodeOp)
def _drop_code(operations: Operations, operation: DropCodeOp) -> None:
    codes = _code_table(operation.row.table)
    operations.execute(sa.delete(codes).where(codes.c.code == operation.row.code))


@renderers.dispatch_for(CreateCodeOp)
def _render_create_code(context: AutogenContext, operation: CreateCodeOp) -> str:
    return f"op.create_code({operation.row.arguments()})"


@renderers.dispatch_for(AlterCodeOp)
def _render_alter_code(context: AutogenContext, operation: AlterCodeOp) -> str:
    return f"op.alter_code({operation.row.arguments()})"


@renderers.dispatch_for(DropCodeOp)
def _render_drop_code(context: AutogenContext, operation: DropCodeOp) -> str:
    return f"op.drop_code({operation.row.table!r}, {operation.row.code!r})"


def _code_ops(connection: sa.Connection, catalog: Catalog) -> Changes:
    inspector = sa.inspect(connection)
    existing: dict[tuple[str, str], CodeRow] = {}
    for table in catalog.code_tables:
        if inspector.has_table(table):
            codes = _code_table(table)
            query = sa.select(codes.c.code, codes.c.name).order_by(codes.c.id)
            existing |= {(table, c): CodeRow(table, c, n) for c, n in connection.execute(query)}
    wanted = {
        (info.code, code): CodeRow(info.code, code, name)
        for info in catalog.code_tables.values()
        for code, name in info.codes.items()
    }
    creates: list[MigrateOperation] = [
        CreateCodeOp(row) for key, row in wanted.items() if key not in existing
    ]
    alters: list[MigrateOperation] = [
        AlterCodeOp(row, existing[key])
        for key, row in wanted.items()
        if key in existing and existing[key] != row
    ]
    drops: list[MigrateOperation] = [
        DropCodeOp(row) for key, row in existing.items() if key not in wanted
    ]
    return creates + alters, drops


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
