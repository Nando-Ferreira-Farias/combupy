"""Normalizing a desired state: instants in UTC and entity types as codes.

Plain dates and naive timestamps are read in the dataset's time zone, or in TIME_ZONE when the
dataset has none. A fact whose period can't be read, or would be empty, is a violation, and is
left out of the normalized state.
"""

from __future__ import annotations

from datetime import datetime

from combupy.facts import Claim, DesiredState
from combupy.periods import InstantLike, Period, PeriodError, instant
from combupy.rules import Violation


def normalize(desired: DesiredState, time_zone: str) -> tuple[DesiredState, list[Violation]]:
    """`desired` normalized, and the violations met on the way."""
    time_zone = desired.dataset.timezone or time_zone
    violations: list[Violation] = []
    claims = []
    for claim in desired.claims:
        try:
            start, end = _period(claim.start, claim.end, time_zone)
        except PeriodError as error:
            violations.append(Violation(desired.dataset.key, f"{claim.key}: {error}"))
            continue
        claims.append(Claim(claim.key, claim.type_code, claim.name, start, end))
    return DesiredState(desired.dataset, tuple(claims)), violations


def _period(
    start: InstantLike | None, end: InstantLike | None, time_zone: str
) -> tuple[datetime | None, datetime | None]:
    period = Period(
        None if start is None else instant(start, time_zone),
        None if end is None else instant(end, time_zone),
    )
    return period.start, period.end
