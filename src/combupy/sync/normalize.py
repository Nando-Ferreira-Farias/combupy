"""Normalizing a desired state: instants in UTC and entity types as codes.

Plain dates and naive timestamps are read in the dataset's time zone, or in TIME_ZONE when the
dataset has none. A dataset with an unknown kind or time zone is a violation. So is a fact whose
period can't be read, or would be empty, and that fact is left out of the normalized state.
"""

from __future__ import annotations

from datetime import datetime

from combupy import conf
from combupy.facts import Claim, Dataset, DesiredState
from combupy.periods import InstantLike, Period, PeriodError, instant
from combupy.rules import Violation
from combupy.schema.tables import DATASET_KINDS


def normalize(desired: DesiredState, time_zone: str) -> tuple[DesiredState, list[Violation]]:
    """`desired` normalized, and the violations met on the way."""
    dataset = desired.dataset
    violations = [Violation(dataset.key, problem) for problem in _problems(dataset)]
    if dataset.timezone is not None and _time_zone_problem(dataset.timezone) is None:
        time_zone = dataset.timezone
    claims = []
    for claim in desired.claims:
        try:
            start, end = _period(claim.start, claim.end, time_zone)
        except PeriodError as error:
            violations.append(Violation(desired.dataset.key, f"{claim.key}: {error}"))
            continue
        claims.append(Claim(claim.key, claim.type_code, claim.name, start, end))
    return DesiredState(desired.dataset, tuple(claims)), violations


def _problems(dataset: Dataset) -> list[str]:
    problems = []
    if dataset.kind not in DATASET_KINDS:
        kinds = f"{', '.join(DATASET_KINDS[:-1])} or {DATASET_KINDS[-1]}"
        problems.append(f"the dataset's kind must be {kinds}, not {dataset.kind!r}")
    if dataset.timezone is not None and (problem := _time_zone_problem(dataset.timezone)):
        problems.append(f"the dataset's time zone {problem}")
    return problems


def _time_zone_problem(name: str) -> str | None:
    try:
        conf.time_zone(name)
    except ValueError as error:
        return str(error)
    return None


def _period(
    start: InstantLike | None, end: InstantLike | None, time_zone: str
) -> tuple[datetime | None, datetime | None]:
    period = Period(
        None if start is None else instant(start, time_zone),
        None if end is None else instant(end, time_zone),
    )
    return period.start, period.end
