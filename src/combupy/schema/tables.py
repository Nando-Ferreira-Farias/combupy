"""The registry's tables, as SQLAlchemy metadata: the core tables and the catalog's own.

`RegistryTables(catalog, schema)` builds them in one schema. Migrations build them with no schema
(the migration environment puts the registry schema first on the search path), so that migration
files never name the schema. Reads and writes build them in the registry schema.

Every versioned fact table gets an exclusion constraint, made with `no_overlap`, that keeps one
dataset's versions of a fact from overlapping (ADR-0002). Validity periods are never empty.

Each entity type that declares attributes gets an attribute table named after its code: the
entity, the dataset, the validity period, and a column per attribute the type declares itself.

Each code table gets a table named after its code: an id, a unique code and a name. A `Code`
attribute's column holds the id of its code's row, and a `Reference` attribute's the id of its
entity. `RegistryTables.attribute_value` reads the code or the entity's key back.

An id is a bigint: `is_id` compares a column with an id that a caller gives, any Python int.

Each relation gets a table named after its code: a column per entity column (`<name>_id`, the
entity's id), the dataset, the validity period, and a column per other column. Its exclusion
constraint keeps one dataset's versions of a relation between the same entities from overlapping.
`RegistryTables.relation_value` reads a column back as versions give it.

To add the catalog's tables, build them in `RegistryTables.__init__` from the catalog.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from functools import partial
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import TSTZRANGE, ExcludeConstraint

from combupy.catalog import Catalog, RelationInfo
from combupy.models import Attribute, Code, Reference

NAMING_CONVENTION = {
    "pk": "pk_%(table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
}

DATASET_KINDS = ("curated", "source", "derived")

COLUMN_TYPES: dict[str, Callable[[], sa.types.TypeEngine[Any]]] = {
    "text": sa.Text,
    "integer": sa.BigInteger,
    "numeric": sa.Numeric,
    "float": sa.Double,
    "boolean": sa.Boolean,
    "date": sa.Date,
    "timestamp": partial(sa.DateTime, timezone=True),
    "code": sa.Integer,
    "reference": sa.BigInteger,
}
"""The column type of each kind of attribute (`Attribute.kind`)."""

BIGINT = range(-(2**63), 2**63)
"""The values a bigint column holds, such as an entity's or a series' id. PostgreSQL refuses a
value beyond them, where a Python int has no bound."""
SMALLINT = range(-(2**15), 2**15)
"""The values a smallint column holds, such as a dataset's priority."""


def is_id(column: sa.ColumnElement[int], id: int) -> sa.ColumnElement[bool]:
    """Whether a row's `column`, a bigint id such as an entity's, is `id`. An id beyond `BIGINT`
    names no row, so the comparison is false, rather than a value that PostgreSQL refuses."""
    return column == id if id in BIGINT else sa.false()


def no_overlap(table: str, *keys: str, period: str = "valid") -> ExcludeConstraint:
    """The exclusion constraint that keeps the versions of a fact, identified by the `keys`
    columns, from overlapping in `period`. It needs the `btree_gist` extension."""
    return ExcludeConstraint(
        *[(key, "=") for key in keys], (period, "&&"), using="gist", name=f"ex_{table}"
    )


def not_empty(period: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(f"NOT isempty({period})", name=f"{period}_not_empty")


class RegistryTables:
    """The registry's tables in one schema (None: the first schema on the search path)."""

    def __init__(self, catalog: Catalog, schema: str | None) -> None:
        self.catalog = catalog
        self.schema = schema
        self.metadata = metadata = sa.MetaData(schema=schema, naming_convention=NAMING_CONVENTION)
        metadata.info["catalog"] = catalog

        self.dataset = sa.Table(
            "dataset",
            metadata,
            sa.Column("id", sa.SmallInteger, sa.Identity(), primary_key=True),
            sa.Column("key", sa.Text, nullable=False, unique=True),
            sa.Column("kind", sa.Text, nullable=False),
            sa.Column("priority", sa.SmallInteger, nullable=False, server_default="0"),
            sa.Column("timezone", sa.Text),
            sa.Column("description", sa.Text, nullable=False, server_default=""),
            sa.CheckConstraint(
                f"kind IN ({', '.join(repr(kind) for kind in DATASET_KINDS)})", name="kind"
            ),
        )
        self.entity_type = sa.Table(
            "entity_type",
            metadata,
            sa.Column("id", sa.Integer, sa.Identity(), primary_key=True),
            sa.Column("code", sa.Text, nullable=False, unique=True),
            sa.Column("name", sa.Text, nullable=False),
            sa.Column("parent_id", sa.Integer, sa.ForeignKey("entity_type.id")),
            sa.Column("is_abstract", sa.Boolean, nullable=False, server_default=sa.false()),
        )
        self.entity = sa.Table(
            "entity",
            metadata,
            sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
            sa.Column("type_id", sa.Integer, sa.ForeignKey("entity_type.id"), nullable=False),
            sa.Column("key", sa.Text, nullable=False, unique=True),
            sa.Column("name", sa.Text, nullable=False),
            sa.Column("lifetime", TSTZRANGE, nullable=False),
            not_empty("lifetime"),
        )
        self.entity_claim = sa.Table(
            "entity_claim",
            metadata,
            sa.Column("entity_id", sa.BigInteger, sa.ForeignKey("entity.id"), primary_key=True),
            sa.Column("dataset_id", sa.SmallInteger, sa.ForeignKey("dataset.id"), primary_key=True),
            sa.Column("type_id", sa.Integer, sa.ForeignKey("entity_type.id"), nullable=False),
            sa.Column("name", sa.Text, nullable=False),
            sa.Column("lifetime", TSTZRANGE, nullable=False),
            not_empty("lifetime"),
        )
        self.hierarchy = sa.Table(
            "hierarchy",
            metadata,
            sa.Column("id", sa.Integer, sa.Identity(), primary_key=True),
            sa.Column("code", sa.Text, nullable=False, unique=True),
            sa.Column("name", sa.Text, nullable=False),
            sa.Column("description", sa.Text, nullable=False, server_default=""),
        )
        self.hierarchy_rule = sa.Table(
            "hierarchy_rule",
            metadata,
            sa.Column("id", sa.Integer, sa.Identity(), primary_key=True),
            sa.Column("hierarchy_id", sa.Integer, sa.ForeignKey("hierarchy.id"), nullable=False),
            sa.Column("parent_type_id", sa.Integer, sa.ForeignKey("entity_type.id")),
            sa.Column("child_type_id", sa.Integer, sa.ForeignKey("entity_type.id"), nullable=False),
            sa.UniqueConstraint(
                "hierarchy_id",
                "parent_type_id",
                "child_type_id",
                postgresql_nulls_not_distinct=True,
            ),
        )
        self.hierarchy_edge = sa.Table(
            "hierarchy_edge",
            metadata,
            sa.Column("hierarchy_id", sa.Integer, sa.ForeignKey("hierarchy.id"), nullable=False),
            sa.Column("child_id", sa.BigInteger, sa.ForeignKey("entity.id"), nullable=False),
            sa.Column("parent_id", sa.BigInteger, sa.ForeignKey("entity.id")),
            sa.Column("dataset_id", sa.SmallInteger, sa.ForeignKey("dataset.id"), nullable=False),
            sa.Column("valid", TSTZRANGE, nullable=False),
            sa.CheckConstraint("parent_id <> child_id", name="not_own_parent"),
            not_empty("valid"),
            no_overlap("hierarchy_edge", "hierarchy_id", "child_id", "dataset_id"),
        )
        self.entity_alias = sa.Table(
            "entity_alias",
            metadata,
            sa.Column("scheme", sa.Text, nullable=False),
            sa.Column("code", sa.Text, nullable=False),
            sa.Column("valid", TSTZRANGE, nullable=False),
            sa.Column("entity_id", sa.BigInteger, sa.ForeignKey("entity.id"), nullable=False),
            sa.Column("dataset_id", sa.SmallInteger, sa.ForeignKey("dataset.id"), nullable=False),
            not_empty("valid"),
            no_overlap("entity_alias", "scheme", "code"),
        )
        self.codes: dict[str, sa.Table] = {
            code: self._code_table(code) for code in catalog.code_tables
        }
        """The code tables, by code."""
        self.attributes: dict[str, sa.Table] = {
            code: self._attribute_table(code, info.attributes)
            for code, info in catalog.entity_types.items()
            if info.attributes
        }
        """The attribute tables, by the code of the entity type that declares the attributes."""
        self.relations: dict[str, sa.Table] = {
            code: self._relation_table(info) for code, info in catalog.relations.items()
        }
        """The relation tables, by the relation's code."""

    def _attribute_table(self, code: str, attributes: Mapping[str, Attribute[Any]]) -> sa.Table:
        return sa.Table(
            code,
            self.metadata,
            sa.Column("entity_id", sa.BigInteger, sa.ForeignKey("entity.id"), nullable=False),
            sa.Column("dataset_id", sa.SmallInteger, sa.ForeignKey("dataset.id"), nullable=False),
            sa.Column("valid", TSTZRANGE, nullable=False),
            *[self._attribute_column(attribute) for attribute in attributes.values()],
            not_empty("valid"),
            no_overlap(code, "entity_id", "dataset_id"),
        )

    def _relation_table(self, info: RelationInfo) -> sa.Table:
        entities = [column.column for column in info.entities.values()]
        return sa.Table(
            info.code,
            self.metadata,
            *[self._attribute_column(column) for column in info.entities.values()],
            sa.Column("dataset_id", sa.SmallInteger, sa.ForeignKey("dataset.id"), nullable=False),
            sa.Column("valid", TSTZRANGE, nullable=False),
            *[self._attribute_column(column) for column in info.columns.values()],
            not_empty("valid"),
            no_overlap(info.code, *entities, "dataset_id"),
        )

    def _attribute_column(self, attribute: Attribute[Any]) -> sa.Column[Any]:
        references = []
        if isinstance(attribute, Code):
            references.append(sa.ForeignKey(f"{attribute.table_code}.id"))
        elif isinstance(attribute, Reference):
            references.append(sa.ForeignKey("entity.id"))
        return sa.Column(
            attribute.column,
            COLUMN_TYPES[attribute.kind](),
            *references,
            nullable=attribute.null,
        )

    def _code_table(self, code: str) -> sa.Table:
        return sa.Table(
            code,
            self.metadata,
            sa.Column("id", sa.Integer, sa.Identity(), primary_key=True),
            sa.Column("code", sa.Text, nullable=False, unique=True),
            sa.Column("name", sa.Text, nullable=False),
        )

    def attribute_value(self, code: str, name: str) -> sa.ColumnElement[Any]:
        """The value of the attribute `name` in the attribute table of the entity type `code`,
        as versions and reads give it: a code or an entity's key rather than its id."""
        attribute = self.catalog.entity_types[code].attributes[name]
        return self._value(self.attributes[code], attribute, f"{code}__{name}")

    def relation_value(self, code: str, name: str) -> sa.ColumnElement[Any]:
        """The value of the column `name` of the relation `code`, entity column or other, as
        versions and reads give it: a code or an entity's key rather than its id."""
        info = self.catalog.relations[code]
        column = info.entities.get(name) or info.columns[name]
        return self._value(self.relations[code], column, f"{code}__{name}")

    def _value(
        self, table: sa.Table, attribute: Attribute[Any], alias: str
    ) -> sa.ColumnElement[Any]:
        """The value of `attribute`'s column of `table`: for a code or an entity, a subquery that
        reads its code or key, with `alias` as its table's alias, labelled with the attribute's
        name."""
        name = attribute.name
        column = table.c[attribute.column]
        if isinstance(attribute, Code):
            codes = self.codes[attribute.table_code]
            value = sa.select(codes.c.code).where(codes.c.id == column)
        elif isinstance(attribute, Reference):
            entity = self.entity.alias(alias)  # Not the entity a read selects.
            value = sa.select(entity.c.key).where(entity.c.id == column)
        else:
            return column
        return value.scalar_subquery().label(name)

    def dataset_columns(self) -> list[sa.Column[Any]]:
        """The dataset table's columns, in the order of `combupy.facts.Dataset`'s fields."""
        names = ("key", "kind", "priority", "timezone", "description")
        return [self.dataset.c[name] for name in names]

    def dataset_rank(self) -> list[sa.ColumnElement[Any]]:
        """What orders datasets as they win: by priority, then by key, as Python sorts keys (by
        code point)."""
        return [self.dataset.c.priority, self.dataset.c.key.collate("C")]

    def code_id(self, table: str, code: str) -> sa.ScalarSelect[Any]:
        """The id of `code`'s row in the code table `table`."""
        codes = self.codes[table]
        return sa.select(codes.c.id).where(codes.c.code == code).scalar_subquery()
