"""What datasets state: the dataset itself, its facts, and a desired state that holds them all.

A desired state is written with references as keys and with instants as the user writes them
(`InstantLike`). Sync normalizes it before planning (see `combupy.sync.normalize`): instants
become UTC datetimes and entity types become codes, so the plan and the registry's state hold
normalized facts of the same classes.

Every fact class has the same shape, which the plan relies on:

- `identity`: what the fact is about, so that two versions with the same identity are versions
  of one fact;
- `values`: what it says, compared to tell an unchanged version from a changed one;
- `start` and `end`: its validity period (an entity's lifetime, for a claim), and `period`, the
  same as a `Period` once the fact is normalized.

To add a kind of fact (attribute versions, edges, relations, aliases), add its class here with
that shape, a field for it on `DesiredState`, and its normalization.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from combupy.models import EntityTypeMeta
from combupy.periods import InstantLike, Period

type DatasetKind = Literal["curated", "source", "derived"]


@dataclass(frozen=True)
class Dataset:
    """A source of facts: a curated folder, a loader or a derivation.

    Priority decides what readers see when datasets disagree: the lowest number wins, and ties go
    to the dataset key that sorts first. Plain dates in the dataset's facts are local days in its
    time zone, or in the TIME_ZONE setting when it has none.
    """

    key: str
    kind: DatasetKind
    priority: int = 0
    timezone: str | None = None
    description: str = ""


@dataclass(frozen=True)
class Claim:
    """A dataset's statement that an entity exists, with the name and lifetime it gives it.

    `type` is the entity type, as its class or its code.
    """

    key: str
    type: EntityTypeMeta | str
    name: str
    start: InstantLike | None = None
    end: InstantLike | None = None

    @property
    def identity(self) -> tuple[str, ...]:
        return (self.key,)

    @property
    def values(self) -> tuple[object, ...]:
        return (self.type_code, self.name)

    @property
    def type_code(self) -> str:
        return self.type if isinstance(self.type, str) else str(self.type._meta.code)

    @property
    def period(self) -> Period:
        """The claimed lifetime, once normalized."""
        return period(self.start, self.end)

    lifetime = period


type Fact = Claim
"""Any fact a dataset states."""


def period(start: InstantLike | None, end: InstantLike | None) -> Period:
    """The period of a normalized fact."""
    assert isinstance(start, datetime | None), start
    assert isinstance(end, datetime | None), end
    return Period(start, end)


@dataclass(frozen=True)
class DesiredState:
    """Everything one dataset states, as it should stand in the registry."""

    dataset: Dataset
    claims: Sequence[Claim] = field(default=())
