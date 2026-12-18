"""Instants and periods: half-open validity periods `[start, end)`, with open ends allowed.

`instant` turns what a user writes into an instant. A plain date means the first instant of that
local day in a time zone; a naive timestamp is local to that time zone too; a timestamp with an
offset is taken as written. Instants are kept in UTC.

`Period` is the value type for lifetimes and validity periods. It is never empty. At the database
boundary it becomes a `tstzrange` (`to_range` and `from_range`), so that the rest of combupy never
handles ranges, whose hashes differ for equal values.

`length_parts` reads a length of time written as text, such as `1 day 12 hours`, as settings and
queries take one, and `length_pattern` is its regular expression.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy.dialects.postgresql import Range

type InstantLike = datetime | date | str
"""What a user may write for an instant: a datetime, a date, or an ISO date or timestamp."""


class PeriodError(ValueError):
    """An instant can't be read, or a period would be empty."""


def instant(value: InstantLike, time_zone: str) -> datetime:
    """The instant `value` means in `time_zone`, in UTC.

    A date (or a `YYYY-MM-DD` string) is the start of that local day. On a day whose local
    midnight doesn't exist, it is the instant the clocks jumped. Raises `PeriodError` for a
    value that isn't an instant, or one beyond the years 1 to 9999 in UTC, which a timestamp
    holds.
    """
    given = value
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value) if len(value) == 10 else datetime.fromisoformat(value)
        except ValueError:
            raise PeriodError(f"{value!r} is not a date or an ISO timestamp") from None
    if not isinstance(value, datetime):
        value = datetime(value.year, value.month, value.day)
    if value.tzinfo is None:
        value = value.replace(tzinfo=ZoneInfo(time_zone))
    try:
        return value.astimezone(UTC)
    except OverflowError:
        raise PeriodError(
            f"{given!r} is out of range: an instant is between the years 1 and 9999, in UTC"
        ) from None


def length_pattern(units: Sequence[str]) -> str:
    """The regular expression of a length of time in `units`: numbers, each followed by a unit
    (which may be plural), separated by spaces, such as `1 day 12 hours`."""
    part = _length_part(units)
    return rf"\s*{part}(?:\s+{part})*\s*"


def length_parts(text: str, units: Sequence[str]) -> list[tuple[int, str]] | None:
    """The parts of the length of time `text` in `units`, each a number and its unit (singular),
    or None if `text` isn't one (see `length_pattern`)."""
    if not re.fullmatch(length_pattern(units), text):
        return None
    return [(int(number), unit) for number, unit in re.findall(_length_part(units), text)]


def _length_part(units: Sequence[str]) -> str:
    return rf"(\d+)\s*({'|'.join(units)})s?"


def _format(value: datetime | None, open_end: str) -> str:
    return open_end if value is None else value.isoformat()


@dataclass(frozen=True)
class Period:
    """A half-open period `[start, end)`. None is an open end; a period is never empty."""

    start: datetime | None = None
    end: datetime | None = None

    def __post_init__(self) -> None:
        if self.start is not None and self.end is not None and self.start >= self.end:
            raise PeriodError(f"the period {self} is empty: its start is not before its end")

    def __str__(self) -> str:
        return f"[{_format(self.start, '-∞')}, {_format(self.end, '∞')})"

    def contains(self, other: Period) -> bool:
        """Whether `other` lies within this period."""
        after_start = self.start is None or (other.start is not None and other.start >= self.start)
        before_end = self.end is None or (other.end is not None and other.end <= self.end)
        return after_start and before_end

    def __contains__(self, moment: datetime) -> bool:
        """Whether the period holds the instant `moment`: `moment in period`."""
        return (self.start is None or self.start <= moment) and (
            self.end is None or moment < self.end
        )

    def overlaps(self, other: Period) -> bool:
        """Whether the two periods share an instant."""
        return (self.start is None or other.end is None or self.start < other.end) and (
            other.start is None or self.end is None or other.start < self.end
        )

    def intersection(self, other: Period) -> Period | None:
        """The instants both periods hold, or None if they share none."""
        if not self.overlaps(other):
            return None
        starts = [start for start in (self.start, other.start) if start is not None]
        ends = [end for end in (self.end, other.end) if end is not None]
        return Period(max(starts, default=None), min(ends, default=None))

    @classmethod
    def span(cls, periods: list[Period]) -> Period:
        """The period from the earliest start to the latest end of `periods` (gaps included)."""
        starts = [period.start for period in periods]
        ends = [period.end for period in periods]
        return cls(
            None if None in starts else min(s for s in starts if s is not None),
            None if None in ends else max(e for e in ends if e is not None),
        )

    def to_range(self) -> Range[datetime]:
        return Range(self.start, self.end, bounds="[)")

    @classmethod
    def from_range(cls, value: Range[datetime]) -> Period:
        return cls(
            None if value.lower is None else value.lower.astimezone(UTC),
            None if value.upper is None else value.upper.astimezone(UTC),
        )
