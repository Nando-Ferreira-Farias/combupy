"""Normalizing a desired state: instants in UTC and references in normalized form.

Plain dates and naive timestamps are read in the dataset's time zone, or in TIME_ZONE when the
dataset has none. A dataset with an unknown kind or time zone is a violation. So is a fact whose
period can't be read, or would be empty, and that fact is left out of the normalized state. Each
kind of fact normalizes its own references (`Fact.normalized`): a claim's entity type becomes its
code.
"""

from __future__ import annotations

from datetime import datetime

from combupy import conf
from combupy.facts import Dataset, DesiredState, Fact
from combupy.periods import InstantLike, Period, PeriodError, instant
from combupy.rules import Violation
from combupy.schema.tables import DATASET_KINDS


def normalize(desired: DesiredState, time_zone: str) -> tuple[DesiredState, list[Violation]]:
    """`desired` normalized, and the violations met on the way."""
    dataset = desired.dataset
    violations = [Violation(dataset.key, problem) for problem in _problems(dataset)]
    if dataset.timezone is not None and _time_zone_problem(dataset.timezone) is None:
        time_zone = dataset.timezone
    facts: list[Fact] = []
    for fact in desired.facts():
        try:
            start, end = _period(fact.start, fact.end, time_zone)
        except PeriodError as error:
            violations.append(Violation(dataset.key, f"{fact.subject}: {error}"))
            continue
        facts.append(fact.normalized(start, end))
    return desired.with_facts(facts), violations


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
