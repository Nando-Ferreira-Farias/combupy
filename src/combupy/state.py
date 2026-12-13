"""The registry's state in memory: every dataset's normalized facts, and what they resolve to.

Sync loads the current state, replaces one dataset's facts with its desired state, and checks the
result with the rules before writing anything. Offline validation (`combupy validate`) builds a
state from a folder alone. Either way, the rules and resolution see the same thing.

Resolution (spec, "Resolution rules"):

- datasets rank by priority, the lowest number first, and ties go to the dataset key that sorts
  first (by code point, as PostgreSQL's "C" collation sorts);
- an entity's name comes from its highest-ranked claim;
- its type is the most specific type its claims give it: claims of a key give types on one
  lineage, a type and types above it (where they don't, which the rules refuse, the type of its
  highest-ranked claim);
- its lifetime runs from the earliest claim start to the latest claim end, gaps included.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from combupy.facts import Claim, Dataset, DesiredState
from combupy.periods import Period

if TYPE_CHECKING:
    from combupy.catalog import Catalog


@dataclass(frozen=True)
class ResolvedEntity:
    """An entity as its claims resolve it."""

    key: str
    type: str
    name: str
    lifetime: Period


def rank(dataset: Dataset) -> tuple[int, str]:
    """The order in which datasets win: by priority, then by key."""
    return (dataset.priority, dataset.key)


@dataclass(frozen=True)
class RegistryState:
    """Every dataset's normalized facts."""

    datasets: Mapping[str, DesiredState] = field(default_factory=dict)
    """Each dataset's facts, by dataset key."""

    def replace(self, desired: DesiredState) -> RegistryState:
        """This state with one dataset's facts replaced by `desired`."""
        return dataclasses.replace(self, datasets={**self.datasets, desired.dataset.key: desired})

    def facts[F](self, kind: type[F]) -> Iterator[tuple[Dataset, F]]:
        """Every dataset's facts of the class `kind`, each with its dataset."""
        for state in self.datasets.values():
            for fact in state.facts():
                if isinstance(fact, kind):
                    yield state.dataset, fact

    def claims(self) -> Iterator[tuple[Dataset, Claim]]:
        """Every dataset's claims, each with its dataset."""
        return self.facts(Claim)

    def entities(self, catalog: Catalog) -> dict[str, ResolvedEntity]:
        """The entities the claims resolve to, by key, with the entity types of `catalog`."""
        claims: dict[str, list[tuple[Dataset, Claim]]] = {}
        for dataset, claim in self.claims():
            claims.setdefault(claim.key, []).append((dataset, claim))
        entities = {}
        for key, ranked in sorted(claims.items()):
            ranked.sort(key=lambda pair: rank(pair[0]))
            top = ranked[0][1]
            types = {claim.type_code for _, claim in ranked}
            entities[key] = ResolvedEntity(
                key=key,
                type=catalog.most_specific(types) or top.type_code,
                name=top.name,
                lifetime=Period.span([claim.lifetime for _, claim in ranked]),
            )
        return entities
