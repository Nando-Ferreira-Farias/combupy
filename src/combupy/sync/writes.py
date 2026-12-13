"""Versioned writes: change a dataset fact by fact, without stating its whole desired state.

    writer = Writer(Dataset("test.sample", kind="curated"))
    writer.claim("cl.site.s", Site, "Site S", start="2015-03-01")
    writer.set("cl.site.s", "2024-03-01", capacity_mw=145)

Each write is a sync of the dataset (`combupy.sync.run.sync_with`). Inside the sync's lock, it
takes the dataset's facts as they stand and changes those the write names. So it plans the same
inserts, closes and deletes as a sync of the desired state it makes, checks the same rules, and
returns the same plan. References are keys, which may name entities that only other datasets
claim.

A change from an instant closes the dataset's version in force then and opens a new one, which
runs to the end of the old one. Later versions stay as they are.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from combupy.catalog import Catalog
from combupy.facts import (
    Alias,
    AttributeVersion,
    Claim,
    Dataset,
    DesiredState,
    Edge,
    Fact,
    RelationVersion,
)
from combupy.models import EntityTypeMeta, HierarchyMeta
from combupy.periods import InstantLike, PeriodError, instant
from combupy.registry import current
from combupy.rules import Violation
from combupy.state import RegistryState
from combupy.sync.normalize import time_zone_of
from combupy.sync.plan import Plan
from combupy.sync.run import sync_with


@dataclass
class _Edit:
    """One write's change to its dataset's facts, which are normalized as the registry holds
    them."""

    dataset: Dataset
    state: RegistryState
    catalog: Catalog
    time_zone: str
    facts: list[Fact] = field(init=False)
    violations: list[Violation] = field(default_factory=list)

    def __post_init__(self) -> None:
        stated = self.state.datasets.get(self.dataset.key)
        self.facts = stated.facts() if stated else []

    def desired(self) -> DesiredState:
        return DesiredState(self.dataset).with_facts(self.facts)

    def problem(self, subject: str, message: str) -> None:
        self.violations.append(Violation(self.dataset.key, f"{subject}: {message}"))

    def instant(self, subject: str, value: InstantLike) -> datetime | None:
        """The instant `value` means in the dataset's time zone, or None (a violation)."""
        try:
            return instant(value, self.time_zone)
        except PeriodError as error:
            self.problem(subject, str(error))
            return None

    def versions[F: Fact](self, kind: type[F], identity: tuple[object, ...]) -> list[F]:
        """The dataset's versions of a fact."""
        return [f for f in self.facts if isinstance(f, kind) and f.identity == identity]

    def change(self, old: Sequence[Fact], new: Sequence[Fact]) -> None:
        """Replace the versions `old` with `new`, where the first of them stood."""
        stays = [not any(fact is version for version in old) for fact in self.facts]
        place = stays.index(False) if False in stays else len(stays)
        kept = [fact for fact, stay in zip(self.facts, stays, strict=True) if stay]
        self.facts = [*kept[:place], *new, *kept[place:]]

    def change_from(self, at: datetime, versions: Sequence[Fact], new: Fact) -> None:
        """Let `new` hold from `at`: the version of `versions` in force then ends at `at`."""
        old = _in_force(versions, at)
        if old is None:
            self.change([], [new])
        elif old.period.start == at:
            self.change([old], [new])
        else:
            self.change([old], [old.normalized(old.period.start, at), new])

    def set(self, key: str, at: datetime, values: dict[str, object]) -> None:
        entity = self.state.entities(self.catalog).get(key)
        if entity is None:
            self.problem(key, "no dataset claims it, so it can't have attributes")
            return
        declaring = {
            name: code
            for code in self.catalog.lineage(entity.type)
            for name in self.catalog.entity_types[code].attributes
        }
        changes: dict[str, dict[str, object]] = {}
        for name, value in values.items():
            if name not in declaring:
                self.problem(key, f"{entity.type} has no attribute {name}")
            else:
                changes.setdefault(declaring[name], {})[name] = value
        for code, named in changes.items():
            versions = self.versions(AttributeVersion, (code, key))
            old = _in_force(versions, at)
            if old is None:
                end = _until(versions, at, entity.lifetime.end)
                self.change_from(at, versions, AttributeVersion(key, code, named, at, end))
            elif not self._same_values(old, named):
                new = AttributeVersion(key, code, {**old.attributes, **named}, at, old.end)
                self.change_from(at, versions, new)

    def move(self, key: str, hierarchy: str, parent: str | None, at: datetime) -> None:
        versions = self.versions(Edge, (hierarchy, key))
        old = _in_force(versions, at)
        if old is not None and old.parent == parent:
            return
        entity = self.state.entities(self.catalog).get(key)
        lifetime_end = entity.lifetime.end if entity else None
        end = old.end if old is not None else _until(versions, at, lifetime_end)
        self.change_from(at, versions, Edge(hierarchy, key, parent, at, end))

    def retire(self, key: str, at: datetime) -> None:
        claim = next(iter(self.versions(Claim, (key,))), None)
        if claim is None:
            self.problem(key, "the dataset doesn't claim it, so it can't retire it")
            return
        lifetime = claim.period
        if at not in lifetime or at == lifetime.start:
            self.problem(
                key,
                f"it can't be retired at {at.isoformat()}, which is not after the start and"
                f" before the end of its claimed lifetime {lifetime}",
            )
            return
        for fact in [fact for fact in self.facts if _about(fact, key)]:
            start = fact.period.start
            if start is not None and start >= at:
                self.change([fact], [])
            elif at in fact.period:
                self.change([fact], [fact.normalized(start, at)])

    def end_alias(self, scheme: str, code: str, at: datetime) -> None:
        old = _in_force(self.versions(Alias, (scheme, code)), at)
        if old is None:
            self.problem(
                f"{scheme} {code}",
                f"the dataset gives it to no entity at {at.isoformat()}, so it can't end there",
            )
        elif old.period.start == at:
            self.change([old], [])
        else:
            self.change([old], [old.normalized(old.period.start, at)])

    def _same_values(self, version: AttributeVersion, values: dict[str, object]) -> bool:
        """Whether `version` already has `values`, read as its attributes' Python types. A value
        that can't be read differs (normalizing the new version reports it)."""
        attributes = self.catalog.entity_types[version.type_code].attributes
        for name, value in values.items():
            try:
                typed = None if value is None else attributes[name].to_python(value, self.time_zone)
            except ValueError:
                return False
            if version.attributes.get(name) != typed:
                return False
        return True


def _about(fact: Fact, key: str) -> bool:
    """Whether `fact` is about the entity `key`: its subject, or one of a relation's entities."""
    if isinstance(fact, RelationVersion):
        return key in fact.entities.values()
    return fact.subject == key


def _in_force[F: Fact](versions: Sequence[F], at: datetime) -> F | None:
    """The version of `versions` in force at `at`, if any."""
    return next((version for version in versions if at in version.period), None)


def _until(versions: Sequence[Fact], at: datetime, end: datetime | None) -> datetime | None:
    """The end of a version opened at `at` while none is in force: the start of the next version,
    else `end` (the end of the entity's lifetime), if it is after `at`."""
    ends = [v.period.start for v in versions if v.period.start is not None and v.period.start > at]
    if end is not None and end > at:
        ends.append(end)
    return min(ends, default=None)


class Writer:
    """Versioned writes to one dataset.

    Each write runs as a sync of the dataset, in one transaction, and returns its plan. A write
    that would break a rule raises `RuleViolationError` with every violation and changes nothing.
    With `dry_run`, writes change nothing and return their plans with their violations instead.
    The writer's dataset is stored as given, as a sync stores a desired state's dataset. Plain
    dates are local days in its time zone, or in TIME_ZONE.
    """

    def __init__(self, dataset: Dataset, *, dry_run: bool = False) -> None:
        self.dataset = dataset
        self.dry_run = dry_run

    def claim(
        self,
        key: str,
        type: EntityTypeMeta | str,
        name: str,
        start: InstantLike | None = None,
        end: InstantLike | None = None,
    ) -> Plan:
        """Claim the entity `key`, of the entity type `type`, with a name and a lifetime.

        The claim replaces the dataset's claim of the key, if it has one. A claim with a subtype of
        the entity's type narrows the entity to it, which keeps its key and its id (see
        `combupy.rules.one_kind_per_key`).
        """
        claim = Claim(key, type, name, start, end)
        return self._write(lambda edit: edit.change(edit.versions(Claim, claim.identity), [claim]))

    def set(self, key: str, at: InstantLike, /, **values: object) -> Plan:
        """Set attributes of the entity `key` from the instant `at`. None sets an attribute to null.

        For each entity type of the entity's lineage that declares some of the attributes, the
        version in force at `at` ends there, and a new one with the new values, and the old
        version's other values, runs from `at` to the old version's end. With no version in force
        at `at`, the new one holds only the new values, and runs until the next version or the end
        of the entity's lifetime. A version whose values don't change stays as it is.
        """
        return self._write_from(key, at, lambda edit, moment: edit.set(key, moment, values))

    def move(
        self, key: str, hierarchy: HierarchyMeta | str, parent: str | None, at: InstantLike
    ) -> Plan:
        """Move the entity `key` under the entity `parent` (None: make it a root) in `hierarchy`,
        given as its class or its code, from the instant `at`.

        The dataset's edge of the entity in force at `at` ends there, and a new one runs from `at`
        to the old edge's end. With no edge in force at `at`, the new one runs until the next edge
        or the end of the entity's lifetime. An edge already under `parent` stays as it is.
        """
        code = Edge(hierarchy, key, parent).hierarchy_code
        return self._write_from(key, at, lambda edit, moment: edit.move(key, code, parent, moment))

    def retire(self, key: str, at: InstantLike) -> Plan:
        """Retire the entity `key` at the instant `at`, as far as the dataset says.

        The dataset's claim of the entity ends at `at`, which must lie inside its lifetime and
        after its start. So do its versions of facts about the entity (its attributes, its edges,
        its aliases, and the relations that name it in any entity column) in force then, and its
        later versions go. Other entities' edges under it stay: a rule refuses them if they now
        outlive it.
        """
        return self._write_from(key, at, lambda edit, moment: edit.retire(key, moment))

    def add_alias(
        self,
        key: str,
        scheme: str,
        code: str,
        start: InstantLike | None = None,
        end: InstantLike | None = None,
    ) -> Plan:
        """Give the entity `key` the code `code` in another system's `scheme`, from `start` to
        `end`."""
        alias = Alias(key, scheme, code, start, end)
        return self._write(lambda edit: edit.change([], [alias]))

    def end_alias(self, scheme: str, code: str, at: InstantLike) -> Plan:
        """End the dataset's version of the code `code` in `scheme` in force at the instant `at`
        there. Later versions of the code stay as they are."""
        subject = f"{scheme} {code}"
        return self._write_from(
            subject, at, lambda edit, moment: edit.end_alias(scheme, code, moment)
        )

    def _write_from(
        self, subject: str, at: InstantLike, change: Callable[[_Edit, datetime], None]
    ) -> Plan:
        def change_from(edit: _Edit) -> None:
            moment = edit.instant(subject, at)
            if moment is not None:
                change(edit, moment)

        return self._write(change_from)

    def _write(self, change: Callable[[_Edit], None]) -> Plan:
        registry = current()
        time_zone = time_zone_of(self.dataset, registry.settings.TIME_ZONE)

        def desired_of(state: RegistryState) -> tuple[DesiredState, list[Violation]]:
            edit = _Edit(self.dataset, state, registry.catalog, time_zone)
            change(edit)
            return edit.desired(), edit.violations

        return sync_with(desired_of, dry_run=self.dry_run)
