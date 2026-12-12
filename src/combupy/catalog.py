"""The catalog: a project's declared structure, read from its models and checked as a whole.

`load_catalog` collects the declarations of the MODELS modules and checks them together, raising
`CatalogError` with every mistake it finds. The resulting `Catalog` is what the rest of combupy
works from: the schema, the rules, sync and the reads.

To add a kind of declaration (attributes, relations, code tables, hierarchies, rules): read it in
`load_catalog`, check it in `_Checker`, and give `Catalog` a lookup for it.
"""

from __future__ import annotations

import sys
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from types import ModuleType
from typing import Any

from combupy.models import Attribute, EntityTypeMeta, is_declaration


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


class Catalog:
    """A project's checked catalog."""

    def __init__(self, entity_types: Iterable[EntityTypeInfo]) -> None:
        self.entity_types: Mapping[str, EntityTypeInfo] = {t.code: t for t in entity_types}
        """The entity types by code, each after its parent type."""

    def lineage(self, code: str) -> list[str]:
        """The codes of the entity type `code` and of every type above it, the root type first."""
        codes: list[str] = []
        parent: str | None = code
        while parent is not None:
            codes.insert(0, parent)
            parent = self.entity_types[parent].parent
        return codes

    def attributes(self, code: str) -> dict[str, Attribute[Any]]:
        """Every attribute an entity of the type `code` has, its parent types' included."""
        return {
            name: attribute
            for ancestor in self.lineage(code)
            for name, attribute in self.entity_types[ancestor].attributes.items()
        }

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
        {id(cls): cls for cls in _declarations(scope)}.values(), key=lambda cls: cls._meta.order
    )
    return _Checker(scope, declarations).check()


def _declarations(scope: list[str]) -> Iterator[EntityTypeMeta]:
    for name, module in list(sys.modules.items()):
        if not _in_scope(name, scope):
            continue
        for value in vars(module).values():
            if is_declaration(value) and value.__module__ == name:
                assert isinstance(value, EntityTypeMeta)
                yield value


def _in_scope(module_name: str, scope: list[str]) -> bool:
    return any(module_name == m or module_name.startswith(f"{m}.") for m in scope)


def _qualified(cls: type) -> str:
    return f"{cls.__module__}.{cls.__qualname__}"


def _join(items: Sequence[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


class _Checker:
    """Checks declarations against each other, collecting every mistake."""

    def __init__(self, scope: list[str], declarations: list[EntityTypeMeta]) -> None:
        self.scope = scope
        self.declarations = declarations
        self.problems: list[str] = []

    def check(self) -> Catalog:
        entity_types = self._entity_types()
        if self.problems:
            raise CatalogError(self.problems)
        return Catalog(entity_types)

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
                    f" {_join([_qualified(c) for c in namesakes])}"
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

    def _parent(self, cls: EntityTypeMeta) -> str | None:
        parents = cls._meta.parents
        if len(parents) > 1:
            self.problems.append(
                f"{_qualified(cls)}: an entity type has one parent type, but it subclasses"
                f" {_join([_qualified(p) for p in parents])}"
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
