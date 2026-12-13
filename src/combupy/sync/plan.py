"""The plan: the inserts, closes and deletes that make a dataset's facts match its desired state.

`plan_entries` compares a dataset's current facts with its desired ones, version by version:

- an identical version: nothing;
- the same identity, start and values, and another end: a close (to an earlier end, a later end
  or an open one);
- anything else: a delete of the old version and an insert of the new one.

It works on every kind of fact through their common shape (see `combupy.facts`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from combupy.facts import Claim, Fact
from combupy.rules import Violation


@dataclass(frozen=True)
class Insert:
    """A version to add."""

    fact: Fact
    op: Literal["insert"] = "insert"


@dataclass(frozen=True)
class Close:
    """A version whose end moves to `end` (None: it reopens to an open end)."""

    fact: Fact
    end: datetime | None
    op: Literal["close"] = "close"


@dataclass(frozen=True)
class Delete:
    """A version to remove."""

    fact: Fact
    op: Literal["delete"] = "delete"


type PlanEntry = Insert | Close | Delete


@dataclass(frozen=True)
class PriorityChange:
    """A dataset's priority moving from `old` to `new`, which may change what readers see."""

    old: int
    new: int


@dataclass(frozen=True)
class Plan:
    """What a sync of one dataset does, or would do."""

    dataset: str
    """The dataset's key."""
    entries: tuple[PlanEntry, ...] = ()
    """Deletes first, then closes, then inserts: the order they are executed in."""
    created: tuple[str, ...] = ()
    """The keys of the entities the sync creates."""
    removed: tuple[str, ...] = ()
    """The keys of the entities the sync removes, as their last claim goes."""
    priority_change: PriorityChange | None = None
    """The change of the dataset's priority, if the sync changes it."""
    violations: tuple[Violation, ...] = ()
    """The rules the sync would break. A sync with violations changes nothing."""
    executed: bool = False
    """Whether the plan was carried out."""


def plan_entries(current: Sequence[Fact], desired: Sequence[Fact]) -> list[PlanEntry]:
    """The entries that turn the `current` versions into the `desired` ones."""
    remaining = {(fact.identity, fact.start, fact.values): fact for fact in current}
    closes: list[PlanEntry] = []
    inserts: list[PlanEntry] = []
    for fact in desired:
        old = remaining.pop((fact.identity, fact.start, fact.values), None)
        if old is None:
            inserts.append(Insert(fact))
        elif old.end != fact.end:
            closes.append(Close(old, fact.period.end))
    deletes: list[PlanEntry] = [Delete(fact) for fact in remaining.values()]
    return deletes + closes + inserts


def keep_left_out(
    entries: Sequence[PlanEntry], desired: Sequence[Fact]
) -> tuple[list[PlanEntry], list[Fact]]:
    """`entries` without the deletes of the versions that `desired` leaves out, and those versions.

    This is a sync with `no_delete`. A version is left out unless `desired` states a version of
    the same fact that takes its place: one that overlaps it, or, for a claim, any claim of the
    key, as a dataset claims a key once. The deletes of the versions that `desired` changes stay,
    so that no version overlaps another of the same fact.
    """
    stated: dict[tuple[type, tuple[object, ...]], list[Fact]] = {}
    for fact in desired:
        stated.setdefault((type(fact), fact.identity), []).append(fact)
    kept: list[Fact] = []
    remaining: list[PlanEntry] = []
    for entry in entries:
        versions = stated.get((type(entry.fact), entry.fact.identity), [])
        if isinstance(entry, Delete) and not any(_replaces(new, entry.fact) for new in versions):
            kept.append(entry.fact)
        else:
            remaining.append(entry)
    return remaining, kept


def _replaces(new: Fact, old: Fact) -> bool:
    """Whether the stated version `new` takes the place of the version `old` of the same fact."""
    return isinstance(new, Claim) or new.period.overlaps(old.period)
