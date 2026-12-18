"""The catalog: a project's declared structure, read from its models and checked as a whole.

`load_catalog` collects the declarations of the MODELS modules and checks them together, raising
`CatalogError` with every mistake it finds. The resulting `Catalog` is what the rest of combupy
works from: the schema, the rules, sync and the reads.

Hierarchies hold their rules, both those their own class declares and those that
`HierarchyRules` classes add. `Catalog.allows` tells whether a hierarchy's rules allow an edge.

Code tables hold their codes. `Code` and `Reference` attributes name a code table or an entity
type of the catalog.

Relations hold their columns: the `Reference` columns are the entity columns, which identify a
version, and the others are typed like attributes.

To add a kind of declaration: read it in `load_catalog`, check it in `_Checker`, and give
`Catalog` a lookup for it.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from types import ModuleType
from typing import Any, cast

from combupy.models import (
    Attribute,
    Code,
    CodeTable,
    CodeTableMeta,
    EntityType,
    EntityTypeMeta,
    Hierarchy,
    HierarchyMeta,
    HierarchyRules,
    HierarchyRulesMeta,
    Reference,
    Relation,
    RelationMeta,
    is_declaration,
)
from combupy.text import listed

RESERVED_NAMES = frozenset(
    {
        "id",
        "key",
        "name",
        "lifetime",
        "objects",
        "claims",
        "attribute_versions",
        "DoesNotExist",
        "MultipleEntitiesReturned",
        "Meta",
        "entity_id",
        "dataset_id",
        "valid",
        "valid_from",
        "valid_to",
    }
)
"""Names an attribute can't have: an entity's own, its attribute table's columns, and the columns
that data files write a version's validity period in."""

CORE_TABLES = frozenset(
    {
        "dataset",
        "entity_type",
        "entity",
        "entity_claim",
        "hierarchy",
        "hierarchy_rule",
        "hierarchy_edge",
        "entity_alias",
        "alembic_version",
    }
)
"""The tables of the registry schema that combupy makes itself (see `combupy.schema.tables`),
which an attribute table, a code table or a relation table can't be named after."""

RESERVED_RELATION_NAMES = frozenset(
    {"dataset", "period", "objects", "Meta", "dataset_id", "valid", "valid_from", "valid_to"}
)
"""Names a relation's column can't have: a version's own, its relation table's columns, and the
columns that data files write a version's validity period in."""


class CatalogError(Exception):
    """The catalog has mistakes. `problems` lists every one."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = list(problems)
        count = "a mistake" if len(problems) == 1 else f"{len(problems)} mistakes"
        super().__init__(f"the catalog has {count}:" + "".join(f"\n  {p}" for p in problems))


@dataclass(frozen=True)
class EntityTypeInfo:
    """An entity type, as the catalog holds it."""

    code: str
    name: str
    parent: str | None
    """The parent type's code."""
    abstract: bool
    declaration: EntityTypeMeta
    """The class that declares it."""
    attributes: Mapping[str, Attribute[Any]] = field(default_factory=dict)
    """The attributes it declares itself, by name (not its parent type's): its table's columns."""


@dataclass(frozen=True)
class HierarchyRule:
    """A (parent type, child type) pair a hierarchy allows. No parent type marks a root type."""

    hierarchy: str
    parent: str | None
    child: str

    def __str__(self) -> str:
        if self.parent is None:
            return f"{self.child} as a root"
        return f"{self.child} under {self.parent}"


@dataclass(frozen=True)
class HierarchyInfo:
    """A hierarchy, as the catalog holds it, with every rule declared for it."""

    code: str
    name: str
    description: str
    rules: tuple[HierarchyRule, ...]
    declaration: HierarchyMeta
    """The class that declares it."""


@dataclass(frozen=True)
class CodeTableInfo:
    """A code table, as the catalog holds it."""

    code: str
    """The code table's code, which is its table's name."""
    codes: Mapping[str, str]
    """The name of each code, by code, in the order they are declared."""
    declaration: CodeTableMeta
    """The class that declares it."""


@dataclass(frozen=True)
class RelationInfo:
    """A relation, as the catalog holds it."""

    code: str
    """The relation's code, which is its table's name."""
    entities: Mapping[str, Reference]
    """Its entity columns by name, in their order: the entity types they require. A version's
    entities identify it."""
    columns: Mapping[str, Attribute[Any]]
    """Its other columns by name, in their order."""
    declaration: RelationMeta
    """The class that declares it."""


class Catalog:
    """A project's checked catalog."""

    def __init__(
        self,
        entity_types: Iterable[EntityTypeInfo],
        hierarchies: Iterable[HierarchyInfo] = (),
        code_tables: Iterable[CodeTableInfo] = (),
        relations: Iterable[RelationInfo] = (),
    ) -> None:
        self.entity_types: Mapping[str, EntityTypeInfo] = {t.code: t for t in entity_types}
        """The entity types by code, each after its parent type."""
        self.hierarchies: Mapping[str, HierarchyInfo] = {h.code: h for h in hierarchies}
        """The hierarchies by code."""
        self.code_tables: Mapping[str, CodeTableInfo] = {c.code: c for c in code_tables}
        """The code tables by code."""
        self.relations: Mapping[str, RelationInfo] = {r.code: r for r in relations}
        """The relations by code."""

    def entity_type_class(self, code: str) -> type[EntityType]:
        """The class that declares the entity type `code`. Raises LookupError for a code the
        catalog doesn't have."""
        if code not in self.entity_types:
            raise LookupError(f"there is no entity type {code}")
        return cast("type[EntityType]", self.entity_types[code].declaration)

    def hierarchy_class(self, code: str) -> type[Hierarchy]:
        """The class that declares the hierarchy `code`. Raises LookupError for a code the catalog
        doesn't have."""
        if code not in self.hierarchies:
            raise LookupError(f"there is no hierarchy {code}")
        return cast("type[Hierarchy]", self.hierarchies[code].declaration)

    def relation_class(self, code: str) -> type[Relation]:
        """The class that declares the relation `code`. Raises LookupError for a code the catalog
        doesn't have."""
        if code not in self.relations:
            raise LookupError(f"there is no relation {code}")
        return cast("type[Relation]", self.relations[code].declaration)

    def lineage(self, code: str) -> list[str]:
        """The codes of the entity type `code` and of every type above it, nearest first."""
        codes: list[str] = []
        current: str | None = code
        while current is not None and current not in codes:
            codes.append(current)
            info = self.entity_types.get(current)
            current = info.parent if info else None
        return codes

    def allows(self, hierarchy: str, parent_type: str | None, child_type: str) -> bool:
        """Whether `hierarchy` lets an entity of `child_type` sit under one of `parent_type`
        (None: be a root). Rules match subtypes on both sides."""
        children = self.lineage(child_type)
        parents = [None] if parent_type is None else self.lineage(parent_type)
        return any(
            rule.child in children and rule.parent in parents
            for rule in self.hierarchies[hierarchy].rules
        )

    def attributes(self, code: str) -> dict[str, Attribute[Any]]:
        """Every attribute an entity of the type `code` has, the root type's first."""
        return {
            name: attribute
            for ancestor in reversed(self.lineage(code))
            for name, attribute in self.entity_types[ancestor].attributes.items()
        }

    def most_specific(self, codes: Iterable[str]) -> str | None:
        """The entity type among `codes` that is each of them or a subtype of each: the most
        specific, when they lie on one lineage (a type and types above it). None when they don't,
        or when there are none."""
        stated = set(codes)
        return next((code for code in sorted(stated) if stated <= set(self.lineage(code))), None)

    def subtypes(self, code: str) -> list[str]:
        """The codes of the entity type `code` and of every type below it."""
        codes = [code]
        for info in self.entity_types.values():
            if info.parent in codes:
                codes.append(info.code)
        return codes


def load_catalog(modules: Iterable[ModuleType]) -> Catalog:
    """Read the catalog that `modules` (the MODELS modules) declare, and check it.

    A declaration belongs to the catalog when one of the modules, or a submodule of one, defines
    it at its top level.
    """
    scope = [module.__name__ for module in modules]
    declarations = sorted(
        _declarations(scope, EntityTypeMeta, is_declaration), key=lambda cls: cls._meta.order
    )
    hierarchies = sorted(
        _declarations(scope, HierarchyMeta, lambda cls: cls is not Hierarchy),
        key=lambda cls: cls._meta.order,
    )
    extensions = sorted(
        _declarations(scope, HierarchyRulesMeta, lambda cls: cls is not HierarchyRules),
        key=lambda cls: cls._meta.order,
    )
    code_tables = sorted(
        _declarations(scope, CodeTableMeta, lambda cls: cls is not CodeTable),
        key=lambda cls: cls._meta.order,
    )
    relations = sorted(
        _declarations(scope, RelationMeta, lambda cls: cls is not Relation),
        key=lambda cls: cls._meta.order,
    )
    return _Checker(scope, declarations, hierarchies, extensions, code_tables, relations).check()


def _declarations[M: type](
    scope: list[str], kind: type[M], declared: Callable[[M], bool]
) -> list[M]:
    """The classes of the metaclass `kind` that the modules in `scope` define at their top level,
    the base classes left out by `declared`."""
    found: dict[int, M] = {}
    for name, module in list(sys.modules.items()):
        if not _in_scope(name, scope):
            continue
        for value in vars(module).values():
            if isinstance(value, kind) and declared(value) and value.__module__ == name:
                found[id(value)] = value
    return list(found.values())


def _in_scope(module_name: str, scope: list[str]) -> bool:
    return any(module_name == m or module_name.startswith(f"{m}.") for m in scope)


def _qualified(cls: type) -> str:
    return f"{cls.__module__}.{cls.__qualname__}"


class _Checker:
    """Checks declarations against each other, collecting every mistake."""

    def __init__(
        self,
        scope: list[str],
        declarations: list[EntityTypeMeta],
        hierarchies: Sequence[HierarchyMeta] = (),
        extensions: Sequence[HierarchyRulesMeta] = (),
        code_tables: Sequence[CodeTableMeta] = (),
        relations: Sequence[RelationMeta] = (),
    ) -> None:
        self.scope = scope
        self.declarations = declarations
        self.hierarchies = hierarchies
        self.extensions = extensions
        """The declarations of more rules for a hierarchy."""
        self.code_tables = code_tables
        self.relations = relations
        self.problems: list[str] = []

    def check(self) -> Catalog:
        entity_types = self._entity_types()
        self._check_attributes(entity_types)
        hierarchies = self._hierarchies({info.code for info in entity_types})
        code_tables = self._code_tables(entity_types)
        self._check_references(entity_types, code_tables)
        relations = self._relations(entity_types, code_tables)
        if self.problems:
            raise CatalogError(self.problems)
        return Catalog(entity_types, hierarchies, code_tables, relations)

    def _entity_types(self) -> list[EntityTypeInfo]:
        by_code: dict[str, list[EntityTypeMeta]] = {}
        for cls in self.declarations:
            if cls._meta.code is not None:
                by_code.setdefault(cls._meta.code, []).append(cls)
        reported: set[str] = set()
        entity_types = []
        for cls in self.declarations:
            meta = cls._meta
            parent = self._parent(cls)
            if meta.code is None:
                self.problems.append(f"{_qualified(cls)}: its Meta has no code")
                continue
            namesakes = by_code[meta.code]
            if len(namesakes) > 1 and meta.code not in reported:
                reported.add(meta.code)
                times = "twice" if len(namesakes) == 2 else f"{len(namesakes)} times"
                self.problems.append(
                    f"the entity type code {meta.code} is declared {times}:"
                    f" {listed([_qualified(c) for c in namesakes])}"
                )
            entity_types.append(
                EntityTypeInfo(
                    code=meta.code,
                    name=meta.name or meta.code,
                    parent=parent,
                    abstract=meta.abstract,
                    declaration=cls,
                    attributes={attribute.name: attribute for attribute in meta.attributes},
                )
            )
        return entity_types

    def _check_attributes(self, entity_types: list[EntityTypeInfo]) -> None:
        by_code = {info.code: info for info in entity_types}
        for info in entity_types:
            where = _qualified(info.declaration)
            if info.attributes and info.code in CORE_TABLES:
                self.problems.append(
                    f"{where}: its attributes would go in a table named {info.code}, one of"
                    " combupy's own tables"
                )
            above: dict[str, str] = {}
            ancestor = by_code.get(info.parent or "")
            while ancestor is not None and ancestor.code != info.code:
                above |= {name: ancestor.code for name in ancestor.attributes if name not in above}
                ancestor = by_code.get(ancestor.parent or "")
            columns: dict[str, str] = {}
            for name, attribute in info.attributes.items():
                column = attribute.column
                if name in above:
                    self.problems.append(
                        f"{where}.{name}: {above[name]}, a type above {info.code}, already has an"
                        f" attribute {name}"
                    )
                elif name in RESERVED_NAMES:
                    self.problems.append(
                        f"{where}.{name}: combupy uses the name {name} itself, so an attribute"
                        " can't have it"
                    )
                elif "__" in name:
                    self.problems.append(
                        f"{where}.{name}: an attribute's name can't contain __, which reads"
                        " filters apart"
                    )
                elif column in RESERVED_NAMES:
                    self.problems.append(
                        f"{where}.{name}: its column would be {column}, which combupy uses itself"
                    )
                elif column in columns:
                    self.problems.append(
                        f"{where}.{name}: its column would be {column}, which is"
                        f" {columns[column]}'s column"
                    )
                columns.setdefault(column, name)

    def _parent(self, cls: EntityTypeMeta) -> str | None:
        parents = cls._meta.parents
        if len(parents) > 1:
            self.problems.append(
                f"{_qualified(cls)}: an entity type has one parent type, but it subclasses"
                f" {listed([_qualified(p) for p in parents])}"
            )
            return None
        if not parents:
            return None
        parent = parents[0]
        if parent not in self.declarations:
            self.problems.append(
                f"{_qualified(cls)}: its parent type {parent._meta.code} is not in the catalog"
                f" ({parent.__module__}, which declares it, is not in MODELS)"
            )
        return parent._meta.code

    def _hierarchies(self, type_codes: set[str]) -> list[HierarchyInfo]:
        codes = self._hierarchy_codes()
        rules: dict[str, list[HierarchyRule]] = {code: [] for code in codes.values()}
        for cls, code in codes.items():
            rules[code] += self._rules(cls, code, cls._meta.rules, type_codes)
        for extension in self.extensions:
            extended = self._extended_hierarchy(extension, codes)
            if extended is not None:
                rules[extended] += self._rules(
                    extension, extended, extension._meta.rules, type_codes
                )
        hierarchies = []
        for cls, code in codes.items():
            unique = list(dict.fromkeys(rules[code]))
            for rule in unique:
                if rules[code].count(rule) > 1:
                    self.problems.append(f"the rule {rule} of {code} is declared more than once")
            meta = cls._meta
            hierarchies.append(
                HierarchyInfo(code, meta.name or code, meta.description, tuple(unique), cls)
            )
        return hierarchies

    def _hierarchy_codes(self) -> dict[HierarchyMeta, str]:
        """The code of every hierarchy declared with one, each code once."""
        codes: dict[HierarchyMeta, str] = {}
        for cls in self.hierarchies:
            code = cls._meta.code
            if code is None:
                self.problems.append(f"{_qualified(cls)}: its Meta has no code")
                continue
            namesakes = [c for c in self.hierarchies if c._meta.code == code]
            if namesakes[0] is cls and len(namesakes) > 1:
                times = "twice" if len(namesakes) == 2 else f"{len(namesakes)} times"
                self.problems.append(
                    f"the hierarchy code {code} is declared {times}:"
                    f" {listed([_qualified(c) for c in namesakes])}"
                )
            if code not in codes.values():
                codes[cls] = code
        return codes

    def _extended_hierarchy(
        self, extension: HierarchyRulesMeta, codes: dict[HierarchyMeta, str]
    ) -> str | None:
        """The code of the hierarchy that `extension` adds rules to, if it is in the catalog."""
        hierarchy = extension._meta.hierarchy
        where = _qualified(extension)
        if isinstance(hierarchy, HierarchyMeta):
            if hierarchy in codes:
                return codes[hierarchy]
            self.problems.append(
                f"{where}: its hierarchy {hierarchy._meta.code} is not in the catalog"
                f" ({hierarchy.__module__}, which declares it, is not in MODELS)"
            )
        elif isinstance(hierarchy, str):
            if hierarchy in codes.values():
                return hierarchy
            self.problems.append(f"{where}: there is no hierarchy {hierarchy} in the catalog")
        else:
            self.problems.append(f"{where}: its Meta names no hierarchy")
        return None

    def _rules(
        self, cls: type, hierarchy: str, declared: object, type_codes: set[str]
    ) -> list[HierarchyRule]:
        """The rules `cls` declares for `hierarchy`, each type known to the catalog."""
        where = _qualified(cls)
        if not isinstance(declared, list | tuple):
            self.problems.append(
                f"{where}: its rules are a list of (parent type, child type) pairs,"
                f" not {declared!r}"
            )
            return []
        rules = []
        for pair in declared:
            if not (isinstance(pair, list | tuple) and len(pair) == 2):
                self.problems.append(
                    f"{where}: a rule is a (parent type, child type) pair, not {pair!r}"
                )
                continue
            parent, child = pair
            if child is None:
                self.problems.append(f"{where}: a rule's child type can't be None: {pair!r}")
                continue
            rule = HierarchyRule(hierarchy, None if parent is None else _code(parent), _code(child))
            unknown = [
                ref
                for ref in (parent, child)
                if ref is not None and not self._known_type(ref, type_codes)
            ]
            for ref in unknown:
                self.problems.append(
                    f"{where}: its rule {rule} names the entity type {_code(ref)},"
                    " which is not in the catalog"
                )
            if not unknown:
                rules.append(rule)
        return rules

    def _known_type(self, ref: object, type_codes: set[str]) -> bool:
        if isinstance(ref, EntityTypeMeta):
            return ref in self.declarations
        return ref in type_codes

    def _code_tables(self, entity_types: list[EntityTypeInfo]) -> list[CodeTableInfo]:
        """The code tables declared with a code, each code once, with their codes."""
        attribute_tables = {info.code for info in entity_types if info.attributes}
        code_tables = []
        for cls in self.code_tables:
            code, where = cls._meta.code, _qualified(cls)
            if code is None:
                self.problems.append(f"{where}: its Meta has no code")
                continue
            namesakes = [c for c in self.code_tables if c._meta.code == code]
            if namesakes[0] is not cls:
                continue
            if len(namesakes) > 1:
                times = "twice" if len(namesakes) == 2 else f"{len(namesakes)} times"
                self.problems.append(
                    f"the code table code {code} is declared {times}:"
                    f" {listed([_qualified(c) for c in namesakes])}"
                )
            if code in CORE_TABLES:
                self.problems.append(
                    f"{where}: its codes would go in a table named {code}, one of combupy's own"
                    " tables"
                )
            elif code in attribute_tables:
                self.problems.append(
                    f"{where}: its codes would go in a table named {code}, which holds the"
                    f" attributes of the entity type {code}"
                )
            code_tables.append(CodeTableInfo(code, self._codes(cls), cls))
        return code_tables

    def _codes(self, cls: CodeTableMeta) -> dict[str, str]:
        """The names of the codes `cls` declares, by code."""
        declared, where = cls._meta.codes, _qualified(cls)
        if isinstance(declared, Mapping):
            pairs = list(declared.items())
        elif isinstance(declared, list | tuple):
            pairs = list(declared)
        else:
            self.problems.append(
                f"{where}: its codes are (code, name) pairs or a mapping of names by code,"
                f" not {declared!r}"
            )
            return {}
        codes: dict[str, str] = {}
        repeated: set[str] = set()
        for pair in pairs:
            if not (
                isinstance(pair, list | tuple)
                and len(pair) == 2
                and all(isinstance(part, str) for part in pair)
            ):
                self.problems.append(
                    f"{where}: a code is a (code, name) pair of strings, not {pair!r}"
                )
                continue
            code, name = pair
            if code in codes:
                if code not in repeated:
                    self.problems.append(f"{where}: the code {code} is declared more than once")
                repeated.add(code)
                continue
            codes[code] = name
        return codes

    def _check_references(
        self, entity_types: list[EntityTypeInfo], code_tables: list[CodeTableInfo]
    ) -> None:
        """Check that each `Code` attribute names a code table of the catalog, and each
        `Reference` attribute an entity type."""
        table_codes = {info.code for info in code_tables}
        type_codes = {info.code for info in entity_types}
        for info in entity_types:
            for name, attribute in info.attributes.items():
                where = f"{_qualified(info.declaration)}.{name}"
                if isinstance(attribute, Code):
                    self._check_named(
                        where, "code table", attribute.table, self.code_tables, table_codes
                    )
                elif isinstance(attribute, Reference):
                    self._check_named(
                        where, "entity type", attribute.to, self.declarations, type_codes
                    )

    def _relations(
        self, entity_types: list[EntityTypeInfo], code_tables: list[CodeTableInfo]
    ) -> list[RelationInfo]:
        """The relations declared with a code, each code once, with their columns."""
        tables = {
            info.code: f"the attributes of the entity type {info.code}"
            for info in entity_types
            if info.attributes
        }
        tables |= {info.code: f"the codes of the code table {info.code}" for info in code_tables}
        relations = []
        for cls in self.relations:
            code, where = cls._meta.code, _qualified(cls)
            if code is None:
                self.problems.append(f"{where}: its Meta has no code")
                continue
            namesakes = [c for c in self.relations if c._meta.code == code]
            if namesakes[0] is not cls:
                continue
            if len(namesakes) > 1:
                times = "twice" if len(namesakes) == 2 else f"{len(namesakes)} times"
                self.problems.append(
                    f"the relation code {code} is declared {times}:"
                    f" {listed([_qualified(c) for c in namesakes])}"
                )
            if code in CORE_TABLES:
                self.problems.append(
                    f"{where}: its versions would go in a table named {code}, one of combupy's own"
                    " tables"
                )
            elif code in tables:
                self.problems.append(
                    f"{where}: its versions would go in a table named {code}, which holds"
                    f" {tables[code]}"
                )
            relations.append(self._relation(cls, code, entity_types, code_tables))
        return relations

    def _relation(
        self,
        cls: RelationMeta,
        code: str,
        entity_types: list[EntityTypeInfo],
        code_tables: list[CodeTableInfo],
    ) -> RelationInfo:
        where = _qualified(cls)
        columns = {column.name: column for column in cls._meta.columns}
        entities = {
            name: column for name, column in columns.items() if isinstance(column, Reference)
        }
        if not entities:
            self.problems.append(
                f"{where}: a relation links entities, so it needs an entity column (a Reference)"
            )
        for name, entity in entities.items():
            if entity.null:
                self.problems.append(
                    f"{where}.{name}: an entity column identifies a version, so it can't be null"
                )
        self._check_relation_columns(where, columns)
        type_codes = {info.code for info in entity_types}
        table_codes = {info.code for info in code_tables}
        for name, column in columns.items():
            if isinstance(column, Code):
                self._check_named(
                    f"{where}.{name}", "code table", column.table, self.code_tables, table_codes
                )
            elif isinstance(column, Reference):
                self._check_named(
                    f"{where}.{name}", "entity type", column.to, self.declarations, type_codes
                )
        others = {name: column for name, column in columns.items() if name not in entities}
        return RelationInfo(code, entities, others, cls)

    def _check_relation_columns(self, where: str, columns: Mapping[str, Attribute[Any]]) -> None:
        names: dict[str, str] = {}
        for name, column in columns.items():
            if name in RESERVED_RELATION_NAMES:
                self.problems.append(
                    f"{where}.{name}: combupy uses the name {name} itself, so a relation's column"
                    " can't have it"
                )
            elif column.column in RESERVED_RELATION_NAMES:
                self.problems.append(
                    f"{where}.{name}: its column would be {column.column}, which combupy uses"
                    " itself"
                )
            elif column.column in names:
                self.problems.append(
                    f"{where}.{name}: its column would be {column.column}, which is"
                    f" {names[column.column]}'s column"
                )
            names.setdefault(column.column, name)

    def _check_named(
        self,
        where: str,
        kind: str,
        ref: CodeTableMeta | EntityTypeMeta | str,
        declared: Sequence[type],
        codes: set[str],
    ) -> None:
        """Check that `ref`, a declaration of `kind` as its class or its code, is in the
        catalog."""
        if isinstance(ref, str):
            if ref not in codes:
                self.problems.append(f"{where}: there is no {kind} {ref} in the catalog")
        elif ref not in declared:
            self.problems.append(
                f"{where}: its {kind} {ref._meta.code} is not in the catalog"
                f" ({ref.__module__}, which declares it, is not in MODELS)"
            )


def _code(ref: object) -> str:
    """The code of the entity type `ref` names, as its class or its code."""
    return str(ref._meta.code) if isinstance(ref, EntityTypeMeta) else str(ref)
