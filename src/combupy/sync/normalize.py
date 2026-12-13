"""Normalizing a desired state: instants in UTC and references in normalized form.

Plain dates and naive timestamps are read in the dataset's time zone, or in TIME_ZONE when the
dataset has none. A dataset with an unknown kind or time zone is a violation. So is a fact whose
period can't be read, or would be empty, and that fact is left out of the normalized state. Each
kind of fact normalizes its own references (`Fact.normalized`): a claim's entity type becomes its
code.

An attribute version's values become the Python types of the catalog's attributes, read in the
same time zone. A version of attributes the catalog doesn't declare, without a value its type
requires, with a value its type can't read, or with a code that its code table lacks is a
violation, and is left out too.
"""

from __future__ import annotations

import dataclasses
from datetime import datetime

from combupy import conf
from combupy.catalog import Catalog
from combupy.facts import AttributeVersion, Dataset, DesiredState, Fact
from combupy.models import Code
from combupy.periods import InstantLike, Period, PeriodError, instant
from combupy.rules import Violation
from combupy.schema.tables import DATASET_KINDS


def normalize(
    desired: DesiredState, time_zone: str, catalog: Catalog
) -> tuple[DesiredState, list[Violation]]:
    """`desired` normalized, and the violations met on the way."""
    dataset = desired.dataset
    violations = [Violation(dataset.key, problem) for problem in _problems(dataset)]
    time_zone = time_zone_of(dataset, time_zone)
    facts: list[Fact] = []
    for fact in desired.facts():
        try:
            start, end = _period(fact.start, fact.end, time_zone)
        except PeriodError as error:
            violations.append(Violation(dataset.key, f"{fact.subject}: {error}"))
            continue
        fact = fact.normalized(start, end)
        if isinstance(fact, AttributeVersion):
            fact, problems = _typed(fact, catalog, time_zone)
            violations += [Violation(dataset.key, f"{fact.key}: {p}") for p in problems]
            if problems:
                continue
        facts.append(fact)
    return desired.with_facts(facts), violations


def time_zone_of(dataset: Dataset, default: str) -> str:
    """The time zone that plain dates in `dataset`'s facts are local to: its own, if it is a known
    one, else `default` (TIME_ZONE)."""
    if dataset.timezone is not None and _time_zone_problem(dataset.timezone) is None:
        return dataset.timezone
    return default


def _typed(
    version: AttributeVersion, catalog: Catalog, time_zone: str
) -> tuple[AttributeVersion, list[str]]:
    """`version` with its values in its attributes' Python types, and what is wrong with it."""
    code = version.type_code
    entity_type = catalog.entity_types.get(code)
    if entity_type is None:
        return version, [f"there is no entity type {code}"]
    declared = entity_type.attributes
    if not declared:
        return version, [f"the entity type {code} has no attributes"]
    problems = [
        f"{code} has no attribute {name}" for name in version.attributes if name not in declared
    ]
    missing = [
        name
        for name, attribute in declared.items()
        if not attribute.null and name not in version.attributes
    ]
    if missing:
        problems.append(f"its {code} version in {version.period} needs {', '.join(missing)}")
    values = {}
    for name, value in version.attributes.items():
        if name in declared:
            attribute = declared[name]
            try:
                values[name] = attribute.to_python(value, time_zone)
            except ValueError as error:
                problems.append(f"{name}: {error}")
                continue
            if isinstance(attribute, Code) and not _known_code(attribute, value, catalog):
                table = attribute.table_code
                problems.append(f"{name}: the code table {table} has no code {value}")
    return dataclasses.replace(version, attributes=values), problems


def _known_code(attribute: Code, code: object, catalog: Catalog) -> bool:
    return code in catalog.code_tables[attribute.table_code].codes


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
