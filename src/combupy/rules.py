"""The registry's rules, checked in Python on every write path (ADR-0001).

`check` takes the registry's state as a write would leave it (every dataset's facts) and returns
every violation, never stopping at the first one, so that a curator fixes their data in one pass.
Sync checks the state its plan would produce, before writing anything. The database keeps only one
rule itself: versions of a fact don't overlap (ADR-0002). Its foreign keys backstop references
(ADR-0001): `series_entity`'s foreign key to `entity` catches the removal of an entity that series
use if a write gets past `entities_that_series_use_stay`, such as one that a point writer races.
`check_offline` checks datasets without the registry, as `combupy validate` does a folder: a key
that none of them claims may be another dataset's, so a reference to it is reported apart, not as
a violation.

Rules see states, never the database. The one thing a state doesn't hold is which entities series
use: with time series on, sync reads the tickers whose series use the entities its write removes,
in one statement, and gives them to the rules as `RuleContext.series_tickers`.

To add a rule, write a function that takes a `RuleContext` and yields violations, and add it to
`RULES`. A rule about facts that reference entities checks each reference with `EntityReferences`,
so that a reference broken by another dataset's write names that dataset too.
"""

from __future__ import annotations

import itertools
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field

from combupy.catalog import Catalog
from combupy.facts import Alias, AttributeVersion, Claim, Dataset, Edge, Fact, RelationVersion
from combupy.models import Reference
from combupy.periods import Period
from combupy.state import RegistryState, rank
from combupy.text import listed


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
    """What a rule checks: the state a write would leave, the catalog, and the state before."""

    state: RegistryState
    catalog: Catalog
    before: RegistryState = field(default_factory=RegistryState)
    """The registry's state before the write (empty when there is no registry, as offline)."""
    unclaimed: set[UnclaimedReference] | None = None
    """None when the state holds every dataset of the registry. Otherwise (offline, see
    `check_offline`) a dataset outside the state may claim a key that no dataset in it claims:
    a reference to such a key breaks no rule, and `EntityReferences` adds it here instead."""
    series_tickers: Mapping[str, Sequence[str]] = field(default_factory=dict)
    """The codes of the tickers whose series use each entity, by key: at least for every entity
    the write removes. Empty when time series are off, and offline."""


@dataclass(frozen=True, order=True)
class UnclaimedReference:
    """Offline, a dataset references the entity `key`, which no dataset being checked claims.

    Another dataset must claim it. Nothing else about the reference can be checked offline:
    neither the entity's type nor its lifetime.
    """

    dataset: str
    key: str


@dataclass(frozen=True)
class Unclaimed:
    """A fact references an entity that no dataset claims. `now_that` names the datasets that
    the write leaves without their claims of it (`EntityReferences.now_that`)."""

    now_that: str


@dataclass(frozen=True)
class WrongType:
    """A fact references an entity of an entity type other than the one it expects."""

    actual: str
    """The entity's type."""


@dataclass(frozen=True)
class OutsideLifetime:
    """A fact's validity period doesn't lie within the lifetime of an entity it references.
    `now_that` names the datasets that the write leaves with other claims of it, or none."""

    lifetime: Period
    now_that: str


type BrokenReference = Unclaimed | WrongType | OutsideLifetime


class EntityReferences:
    """Checks facts' references to entities against the entities a write would leave.

    A fact references an entity that some dataset claims, of the entity type it expects (or a
    subtype), and only within the entity's lifetime. Every rule checks its kind of fact's
    references here, as each sync re-resolves the entities and re-checks every dataset's facts.
    A reference that another dataset's sync breaks, by dropping or changing its claim, is the
    fact's dataset's violation, and the message names the other dataset too.
    """

    def __init__(self, context: RuleContext) -> None:
        self.catalog = context.catalog
        self.entities = context.state.entities(context.catalog)
        self._claims = _claimed_lifetimes(context.state)
        self._claims_before = _claimed_lifetimes(context.before)
        self._unclaimed = context.unclaimed

    def check(
        self, dataset: Dataset, key: str, period: Period, expected: str | None = None
    ) -> BrokenReference | None:
        """What is wrong with `dataset`'s reference to the entity `key` throughout `period`, or
        None. `expected` is the entity type the reference needs, None for any.

        Offline, a reference to a key that no dataset claims is recorded in the context's
        `unclaimed`, and is not wrong.
        """
        entity = self.entities.get(key)
        if entity is None and self._unclaimed is not None:
            self._unclaimed.add(UnclaimedReference(dataset.key, key))
            return None
        if entity is None:
            return Unclaimed(self.now_that(dataset, key))
        if expected is not None and entity.type not in self.catalog.subtypes(expected):
            return WrongType(entity.type)
        if not entity.lifetime.contains(period):
            return OutsideLifetime(entity.lifetime, self.now_that(dataset, key))
        return None

    def now_that(self, dataset: Dataset, key: str) -> str:
        """A clause that ends a violation of `dataset`'s fact about the entity `key`, naming the
        other datasets whose claims of `key` the write drops or changes. Empty if none do."""
        after = self._claims.get(key, {})
        changes = []
        for other, lifetimes in sorted(self._claims_before.get(key, {}).items()):
            if other == dataset.key or after.get(other) == lifetimes:
                continue
            if other in after:
                changes.append(f"{other} changes its claim of {key}")
            else:
                changes.append(f"{other} no longer claims {key}")
        return f", now that {listed(changes)}" if changes else ""


def _claimed_lifetimes(state: RegistryState) -> dict[str, dict[str, list[Period]]]:
    """The lifetimes that each dataset's claims give each entity, by key and then dataset key."""
    claims: dict[str, dict[str, list[Period]]] = {}
    for dataset, claim in state.claims():
        claims.setdefault(claim.key, {}).setdefault(dataset.key, []).append(claim.lifetime)
    return claims


def known_entity_types(context: RuleContext) -> Iterable[Violation]:
    """A claim names an entity type of the catalog."""
    for dataset, claim in context.state.claims():
        if claim.type_code not in context.catalog.entity_types:
            yield Violation(dataset.key, f"{claim.key}: there is no entity type {claim.type_code}")


def no_abstract_entities(context: RuleContext) -> Iterable[Violation]:
    """No entity has an abstract type as its own type: the most specific type its claims give it.

    A claim may give an entity an abstract type above the type another claim gives it.
    """
    entities = context.state.entities(context.catalog)
    for dataset, claim in context.state.claims():
        own_type = entities[claim.key].type
        entity_type = context.catalog.entity_types.get(own_type)
        if claim.type_code == own_type and entity_type is not None and entity_type.abstract:
            yield Violation(
                dataset.key,
                f"{claim.key}: {own_type} is an abstract type, so no entity can have it as its"
                " own type",
            )


def one_kind_per_key(context: RuleContext) -> Iterable[Violation]:
    """A key never means two kinds of thing: the entity types that the claims of a key give it,
    and the type the entity had before the write, lie on one lineage (a type and types above it).

    So a claim may narrow an entity to a subtype of its type, as when a catalog splits a type into
    subtypes, or widen it to a type above, and the entity keeps its key and its id. A claim that
    gives it a type off that lineage, such as another subtype of its parent type, is refused, even
    from the entity's only claimant: to give the key such a type, a dataset first syncs without
    its claim, so that the entity goes, and then claims the key anew.

    The violation goes to the claim that the write adds or changes, and names the other claim.
    Of two such claims, it goes to the one of the dataset that ranks after the other.
    """
    catalog = context.catalog
    existing = context.before.entities(catalog)
    stored = {(dataset.key, claim) for dataset, claim in context.before.claims()}
    claims: dict[str, list[tuple[Dataset, Claim]]] = {}
    for dataset, claim in context.state.claims():
        if claim.type_code in catalog.entity_types:
            claims.setdefault(claim.key, []).append((dataset, claim))
    for key, stated in claims.items():
        entity = existing.get(key)
        refused: set[tuple[str, Claim]] = set()
        for dataset, claim in stated:
            if entity is None or (dataset.key, claim) in stored:
                continue
            if catalog.most_specific([entity.type, claim.type_code]) is None:
                refused.add((dataset.key, claim))
                yield Violation(
                    dataset.key,
                    f"{key}: it is {_a(entity.type)}, so it can't be claimed as"
                    f" {_a(claim.type_code)}",
                )
        for pair in itertools.combinations(stated, 2):
            (first, one), (second, other) = pair
            if first.key == second.key or {(first.key, one), (second.key, other)} & refused:
                continue
            if catalog.most_specific([one.type_code, other.type_code]) is not None:
                continue
            (standing, stands), (writer, claim) = sorted(
                pair,
                key=lambda stating: ((stating[0].key, stating[1]) not in stored, rank(stating[0])),
            )
            yield Violation(
                writer.key,
                f"{key}: {standing.key} claims it as {_a(stands.type_code)}, so it can't be"
                f" claimed as {_a(claim.type_code)}",
            )


def one_claim_per_key(context: RuleContext) -> Iterable[Violation]:
    """A dataset claims a key once."""
    for desired in context.state.datasets.values():
        seen: set[str] = set()
        for claim in desired.claims:
            if claim.key in seen:
                yield Violation(desired.dataset.key, f"{claim.key} is claimed twice")
            seen.add(claim.key)


def edges_of_entities(context: RuleContext) -> Iterable[Violation]:
    """An edge names a hierarchy of the catalog and entities that some dataset claims, never a
    child as its own parent, and lies within the lifetimes of the child and the parent."""
    references = EntityReferences(context)
    for dataset, edge in context.state.facts(Edge):
        hierarchy, period, parent = edge.hierarchy_code, edge.period, edge.parent
        problems = []
        if hierarchy not in context.catalog.hierarchies:
            problems.append(f"there is no hierarchy {hierarchy}")
        match references.check(dataset, edge.child, period):
            case Unclaimed(now_that):
                problems.append(
                    f"no dataset claims it, so it can't have an edge in {hierarchy}{now_that}"
                )
            case OutsideLifetime(lifetime, now_that):
                problems.append(
                    f"its edge in {hierarchy} in {period} lies outside its lifetime"
                    f" {lifetime}{now_that}"
                )
        if parent == edge.child:
            problems.append(f"it can't be its own parent in {hierarchy}")
        elif parent is not None:
            match references.check(dataset, parent, period):
                case Unclaimed(now_that):
                    problems.append(
                        f"no dataset claims {parent}, so it can't be its parent in"
                        f" {hierarchy}{now_that}"
                    )
                case OutsideLifetime(lifetime, now_that):
                    problems.append(
                        f"its edge in {hierarchy} in {period} lies outside the lifetime"
                        f" {lifetime} of its parent {parent}{now_that}"
                    )
        for problem in problems:
            yield Violation(dataset.key, f"{edge.child}: {problem}")


def edges_follow_hierarchy_rules(context: RuleContext) -> Iterable[Violation]:
    """An edge follows its hierarchy's rules, which match subtypes on both sides: a rule allows
    the child's type under the parent's, or as a root for an edge with no parent."""
    entities = context.state.entities(context.catalog)
    for dataset, edge in context.state.facts(Edge):
        hierarchy = edge.hierarchy_code
        child = entities.get(edge.child)
        parent = None if edge.parent is None else entities.get(edge.parent)
        if hierarchy not in context.catalog.hierarchies or child is None:
            continue
        if edge.parent is not None and parent is None:
            continue
        if context.catalog.allows(hierarchy, parent.type if parent else None, child.type):
            continue
        place = "as a root" if parent is None else f"under {_a(parent.type)} ({parent.key})"
        yield Violation(
            dataset.key, f"{edge.child}: {hierarchy} does not allow {_a(child.type)} {place}"
        )


def overlapping_versions[F: Fact](
    context: RuleContext, kind: type[F]
) -> Iterator[tuple[Dataset, F, F]]:
    """Each pair of one dataset's versions of the same fact, of the class `kind`, whose validity
    periods overlap, with the dataset."""
    for desired in context.state.datasets.values():
        versions: dict[tuple[object, ...], list[F]] = {}
        for fact in desired.facts():
            if isinstance(fact, kind):
                versions.setdefault(fact.identity, []).append(fact)
        for same_fact in versions.values():
            for first, second in itertools.combinations(same_fact, 2):
                if first.period.overlaps(second.period):
                    yield desired.dataset, first, second


def one_parent_at_a_time(context: RuleContext) -> Iterable[Violation]:
    """A dataset places a child under one parent at a time in a hierarchy: its edges of the child
    there never overlap."""
    for dataset, first, second in overlapping_versions(context, Edge):
        yield Violation(
            dataset.key,
            f"{first.child}: it has two parents at once in {first.hierarchy_code}:"
            f" {_parent(first)} in {first.period} and {_parent(second)} in {second.period}",
        )


def no_cycles(context: RuleContext) -> Iterable[Violation]:
    """No loop of edges in a hierarchy shares an instant, whichever datasets state its edges and
    whatever their priorities, so that no combination of datasets ever shows readers a loop.

    Edges that would form a loop only at different instants are fine. Each cycle is reported
    once, on an edge that the write adds, and names the cycle's other edges.
    """
    stored = {(dataset.key, edge) for dataset, edge in context.before.facts(Edge)}
    parents: dict[tuple[str, str], list[tuple[Dataset, Edge]]] = {}
    for dataset, edge in context.state.facts(Edge):
        if edge.parent is not None and edge.parent != edge.child:
            parents.setdefault((edge.hierarchy_code, edge.child), []).append((dataset, edge))
    edges = [pair for pairs in parents.values() for pair in pairs]
    edges.sort(key=lambda pair: (pair[0].key, pair[1]) in stored)
    in_reported_cycles: set[tuple[str, Edge]] = set()
    for dataset, edge in edges:
        if (dataset.key, edge) in in_reported_cycles:
            continue
        cycle = _cycle(parents, dataset, edge)
        if cycle is None:
            continue
        in_reported_cycles.update((d.key, e) for d, e in cycle)
        added = next((i for i, (d, e) in enumerate(cycle) if (d.key, e) not in stored), 0)
        (writer, closing), *others = cycle[added:] + cycle[:added]
        rest = [f"{d.key} places {e.child} under {e.parent} in {e.period}" for d, e in others]
        yield Violation(
            writer.key,
            f"{closing.child}: placing it under {closing.parent} in {closing.hierarchy_code} in"
            f" {closing.period} makes a cycle, as {listed(rest)}",
        )


type _Step = tuple[str, Period]
"""A node that a walk up a hierarchy reached, and the instants every edge on the way shares."""


def _cycle(
    parents: Mapping[tuple[str, str], Sequence[tuple[Dataset, Edge]]], dataset: Dataset, edge: Edge
) -> list[tuple[Dataset, Edge]] | None:
    """The shortest cycle that `edge` closes with the edges in `parents` (each child's edges with
    a parent, by hierarchy and child), among those whose edges all share an instant: `edge`, then
    the edges from its parent up to its child. None if there is no such cycle."""
    assert edge.parent is not None
    start: _Step = (edge.parent, edge.period)
    came_from: dict[_Step, tuple[_Step, tuple[Dataset, Edge]] | None] = {start: None}
    queue = deque([start])
    while queue:
        step = queue.popleft()
        node, shared = step
        if node == edge.child:
            path = []
            while (previous := came_from[step]) is not None:
                step, up = previous
                path.append(up)
            return [(dataset, edge), *reversed(path)]
        for up in parents.get((edge.hierarchy_code, node), ()):
            parent, still_shared = up[1].parent, shared.intersection(up[1].period)
            if parent is None or still_shared is None or (parent, still_shared) in came_from:
                continue
            came_from[parent, still_shared] = (step, up)
            queue.append((parent, still_shared))
    return None


def _parent(edge: Edge) -> str:
    return "no parent (a root)" if edge.parent is None else edge.parent


def _a(code: str) -> str:
    """`code` with its indefinite article."""
    return f"{'an' if code[:1] in tuple('aeiou') else 'a'} {code}"


def one_entity_per_alias(context: RuleContext) -> Iterable[Violation]:
    """A code means one entity at a time: the versions of a (scheme, code) never overlap, across
    all datasets, even when they give the code to the same entity.

    The violation goes to the version that the write adds, and names the version it overlaps.
    """
    stored = {(dataset.key, alias) for dataset, alias in context.before.facts(Alias)}
    codes: dict[tuple[str, ...], list[tuple[Dataset, Alias]]] = {}
    for dataset, alias in context.state.facts(Alias):
        codes.setdefault(alias.identity, []).append((dataset, alias))
    for versions in codes.values():
        for (other_dataset, other), (dataset, alias) in itertools.combinations(versions, 2):
            if not alias.period.overlaps(other.period):
                continue
            if (dataset.key, alias) in stored:
                (other_dataset, other), (dataset, alias) = (dataset, alias), (other_dataset, other)
            code = f"{alias.scheme} {alias.code}"
            yield Violation(
                dataset.key,
                f"{alias.key}: {code} can't be its alias in {alias.period}:"
                f" {other_dataset.key} already gives {code} to {other.key} in {other.period}",
            )


def aliases_of_entities(context: RuleContext) -> Iterable[Violation]:
    """An alias names an entity that some dataset claims, and lies within the entity's lifetime."""
    references = EntityReferences(context)
    for dataset, alias in context.state.facts(Alias):
        code = f"{alias.scheme} {alias.code}"
        match references.check(dataset, alias.key, alias.period):
            case Unclaimed(now_that):
                problem = f"no dataset claims it, so it can't have the alias {code}{now_that}"
            case OutsideLifetime(lifetime, now_that):
                problem = (
                    f"its alias {code} in {alias.period} lies outside its lifetime"
                    f" {lifetime}{now_that}"
                )
            case _:
                continue
        yield Violation(dataset.key, f"{alias.key}: {problem}")


def attribute_versions_of_entities(context: RuleContext) -> Iterable[Violation]:
    """An attribute version is about an entity that some dataset claims, of the entity type that
    declares the attributes (or a subtype), and lies within the entity's lifetime."""
    references = EntityReferences(context)
    for dataset, version in context.state.facts(AttributeVersion):
        code = version.type_code
        match references.check(dataset, version.key, version.period, expected=code):
            case Unclaimed(now_that):
                problem = f"no dataset claims it, so it can't have {code} attributes{now_that}"
            case WrongType(actual):
                problem = f"it is a {actual}, not a {code}, so it can't have {code} attributes"
            case OutsideLifetime(lifetime, now_that):
                problem = (
                    f"its {code} version in {version.period} lies outside its lifetime"
                    f" {lifetime}{now_that}"
                )
            case _:
                continue
        yield Violation(dataset.key, f"{version.key}: {problem}")


def one_attribute_version_at_a_time(context: RuleContext) -> Iterable[Violation]:
    """A dataset's versions of an entity's attributes of one entity type never overlap."""
    for dataset, first, second in overlapping_versions(context, AttributeVersion):
        yield Violation(
            dataset.key,
            f"{first.key}: its {first.type_code} versions in {first.period} and {second.period}"
            " overlap",
        )


def entity_reference_problem(
    references: EntityReferences,
    dataset: Dataset,
    *,
    column: str,
    expected: str,
    key: str,
    period: Period,
) -> str | None:
    """What is wrong with `dataset`'s reference to the entity `key` in `column` during `period`,
    or None. The entity must be claimed, of the entity type `expected` or a subtype of it, and
    exist throughout `period`.

    Any kind of fact with a column that references an entity checks it with this.
    """
    match references.check(dataset, key, period, expected):
        case Unclaimed(now_that):
            return f"{column} references {key}, which no dataset claims{now_that}"
        case WrongType(actual):
            return f"{column} must be {_a(expected)}, but {key} is {_a(actual)}"
        case OutsideLifetime(lifetime, now_that):
            return (
                f"{column} references {key} in {period}, outside its lifetime {lifetime}{now_that}"
            )
    return None


def attribute_references(context: RuleContext) -> Iterable[Violation]:
    """An attribute version's `Reference` attributes name entities that some dataset claims, of
    the attribute's entity type (or a subtype), throughout the version's validity period."""
    references = EntityReferences(context)
    for dataset, version in context.state.facts(AttributeVersion):
        entity_type = context.catalog.entity_types.get(version.type_code)
        declared = entity_type.attributes if entity_type else {}
        for name, value in version.attributes.items():
            attribute = declared.get(name)
            if not isinstance(attribute, Reference):
                continue
            problem = entity_reference_problem(
                references,
                dataset,
                column=name,
                expected=attribute.type_code,
                key=str(value),
                period=version.period,
            )
            if problem is not None:
                yield Violation(dataset.key, f"{version.key}: {problem}")


def relation_references(context: RuleContext) -> Iterable[Violation]:
    """A relation version's entity columns name entities that some dataset claims, of the
    column's entity type (or a subtype), throughout the version's validity period."""
    references = EntityReferences(context)
    for dataset, version in context.state.facts(RelationVersion):
        relation = context.catalog.relations.get(version.relation_code)
        columns = relation.entities if relation else {}
        for name, key in version.entities.items():
            if name not in columns:
                continue
            problem = entity_reference_problem(
                references,
                dataset,
                column=name,
                expected=columns[name].type_code,
                key=key,
                period=version.period,
            )
            if problem is not None:
                yield Violation(dataset.key, f"{version.subject}: {problem}")


def one_relation_version_at_a_time(context: RuleContext) -> Iterable[Violation]:
    """A dataset's versions of a relation between the same entities never overlap."""
    for dataset, first, second in overlapping_versions(context, RelationVersion):
        yield Violation(
            dataset.key,
            f"{first.subject}: its versions in {first.period} and {second.period} overlap",
        )


def entities_that_series_use_stay(context: RuleContext) -> Iterable[Violation]:
    """An entity that series use is never removed: its last claim can't go while they use it, so
    that every point belongs to an entity that exists. Deleting the series, or their tickers,
    frees it.

    Each such entity is one violation, which names the tickers whose series use it, and goes to
    the dataset that ranks first among those whose claims of it the write drops. The rule finds
    nothing unless the sync gives it `RuleContext.series_tickers`, as it does with time series
    on.
    """
    if not context.series_tickers:
        return
    entities = context.state.entities(context.catalog)
    dropping: dict[str, list[Dataset]] = {}
    for dataset, claim in context.before.claims():
        if claim.key in context.series_tickers and claim.key not in entities:
            dropping.setdefault(claim.key, []).append(dataset)
    for key, datasets in sorted(dropping.items()):
        tickers = listed(sorted(context.series_tickers[key]))
        yield Violation(
            min(datasets, key=rank).key,
            f"{key}: it can't be removed while series of {tickers} use it",
        )


RULES: list[Callable[[RuleContext], Iterable[Violation]]] = [
    one_claim_per_key,
    known_entity_types,
    no_abstract_entities,
    one_kind_per_key,
    edges_of_entities,
    edges_follow_hierarchy_rules,
    one_parent_at_a_time,
    no_cycles,
    aliases_of_entities,
    one_entity_per_alias,
    attribute_versions_of_entities,
    one_attribute_version_at_a_time,
    attribute_references,
    relation_references,
    one_relation_version_at_a_time,
    entities_that_series_use_stay,
]


def check(
    state: RegistryState,
    catalog: Catalog,
    *,
    before: RegistryState | None = None,
    series_tickers: Mapping[str, Sequence[str]] | None = None,
) -> list[Violation]:
    """Every violation of the rules in `state`, which a write would make of `before`.
    `series_tickers` gives the tickers whose series use the entities the write removes (see
    `RuleContext.series_tickers`)."""
    context = RuleContext(
        state, catalog, before or RegistryState(), series_tickers=series_tickers or {}
    )
    return [violation for rule in RULES for violation in rule(context)]


def check_offline(
    state: RegistryState, catalog: Catalog
) -> tuple[list[Violation], list[UnclaimedReference]]:
    """Every violation of the rules in `state`, which holds some datasets without the registry
    (as `combupy validate` checks a folder), and the keys its datasets reference but none of
    them claims, sorted.

    A dataset outside `state` may claim such a key, so a reference to it is no violation. Every
    other rule holds as it does online, with the lifetimes and types that the claims in `state`
    give the entities.
    """
    unclaimed: set[UnclaimedReference] = set()
    context = RuleContext(state, catalog, unclaimed=unclaimed)
    violations = [violation for rule in RULES for violation in rule(context)]
    return violations, sorted(unclaimed)
