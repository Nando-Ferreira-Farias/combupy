"""The registry's rules, checked in Python on every write path (ADR-0001).

`check` takes the registry's state as a write would leave it (every dataset's facts) and returns
every violation, never stopping at the first one, so that a curator fixes their data in one pass.
Sync checks the state its plan would produce, before writing anything. The database keeps only one
rule itself: versions of a fact don't overlap (ADR-0002).

To add a rule, write a function that takes a `RuleContext` and yields violations, and add it to
`RULES`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from combupy.catalog import Catalog
from combupy.state import RegistryState


@dataclass(frozen=True)
class Violation:
    """A broken rule: what is wrong, and which dataset states it."""

    dataset: str
    message: str

    def __str__(self) -> str:
        return f"{self.dataset}: {self.message}"


class RuleViolationError(Exception):
    """A write would break the registry's rules. `violations` lists every one."""

    def __init__(self, violations: Sequence[Violation]) -> None:
        self.violations = list(violations)
        count = "a rule" if len(violations) == 1 else f"{len(violations)} rules"
        super().__init__(f"the write breaks {count}:" + "".join(f"\n  {v}" for v in violations))


@dataclass(frozen=True)
class RuleContext:
    """What a rule checks: the state a write would leave, and the catalog."""

    state: RegistryState
    catalog: Catalog


def known_entity_types(context: RuleContext) -> Iterable[Violation]:
    """A claim names an entity type of the catalog."""
    for dataset, claim in context.state.claims():
        if claim.type_code not in context.catalog.entity_types:
            yield Violation(dataset.key, f"{claim.key}: there is no entity type {claim.type_code}")


def no_abstract_entities(context: RuleContext) -> Iterable[Violation]:
    """No entity has an abstract type as its own type."""
    for dataset, claim in context.state.claims():
        entity_type = context.catalog.entity_types.get(claim.type_code)
        if entity_type is not None and entity_type.abstract:
            yield Violation(
                dataset.key,
                f"{claim.key}: {claim.type_code} is an abstract type, so no entity can have it"
                " as its own type",
            )


def one_claim_per_key(context: RuleContext) -> Iterable[Violation]:
    """A dataset claims a key once."""
    for desired in context.state.datasets.values():
        seen: set[str] = set()
        for claim in desired.claims:
            if claim.key in seen:
                yield Violation(desired.dataset.key, f"{claim.key} is claimed twice")
            seen.add(claim.key)


RULES: list[Callable[[RuleContext], Iterable[Violation]]] = [
    one_claim_per_key,
    known_entity_types,
    no_abstract_entities,
]


def check(state: RegistryState, catalog: Catalog) -> list[Violation]:
    """Every violation of the rules in `state`."""
    context = RuleContext(state, catalog)
    return [violation for rule in RULES for violation in rule(context)]
