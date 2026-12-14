"""The query model's JSON Schema: a client checks a query against it before sending it, so it
describes every form the query model reads, the short forms included, and only those.

The queries are the forms of spec #3's query model section. The tests have no JSON Schema
library, so `conforms` checks the few keywords the schema uses, and fails on any other.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import pytest
from pydantic import ValidationError

from combupy.timeseries import Query

PLANT = "power_plant"

SPEC_QUERIES: list[dict[str, Any]] = [
    {
        "ticker": "POWERGEN",
        "dimensions": {"power_plant": 23234, "fuel": ["diesel", "fuel_oil"], "scenario": "keep"},
    },
    {
        "ticker": "POWERGEN",
        "from": "2026-01-01",
        "until": "2026-02-01",
        "until_inclusive": True,
        "time_zone": "America/Santiago",
        "dimensions": {
            "power_plant": {
                "reduce": "sum",
                "under": {
                    "entity": "cl.region.nuble",
                    "hierarchy": "geo_admin",
                    "as_of": "2019-06-01",
                },
            },
            "fuel": {"reduce": "count", "include": ["diesel", "fuel_oil"]},
            "scenario": {"keep": {"exclude": ["low"]}},
        },
        "resample": {"every": "1 day", "agg": "sum"},
    },
    {
        "ticker": "POWERGEN",
        "dimensions": {
            "power_plant": {"reduce": "mean", "exclude": [23234]},
            "fuel": "pivot",
            "scenario": {"pivot": {"include": ["avg"]}},
        },
    },
    {
        "ticker": "POWERGEN",
        "dimensions": {
            "power_plant": {"filter": "cl.plant.antuco", "under": {"entity": 7, "hierarchy": "g"}},
            "fuel": {"keep": {"include": "diesel"}},
            "scenario": ["keep"],
        },
    },
    *(
        {"ticker": "GENFUEL_FC", "dimensions": {"power_plant": 23234}, "issue": issue}
        for issue in (
            {"known_at": "2026-01-01T12:00"},
            "known_at",
            {"at": "2026-01-01T20:00-03:00"},
            "all",
        )
    ),
]
"""Queries of each form the spec gives: a value or a list to filter by, the words keep and
pivot, the operations' objects with include or exclude and under, the range, resampling, and
each issue mode."""


def malformed(**fields: object) -> dict[str, Any]:
    """A query of POWERGEN's plants, with `fields`."""
    return {"ticker": "POWERGEN", "dimensions": {PLANT: "keep"}, **fields}


MALFORMED: list[dict[str, Any]] = [
    malformed(dimensions={PLANT: True}),
    malformed(dimensions={PLANT: []}),
    malformed(dimensions={PLANT: {"reduce": "median"}}),
    malformed(dimensions={PLANT: {"keep": {}, "pivot": {}}}),
    malformed(dimensions={PLANT: {"keep": {"include": []}}}),
    malformed(dimensions={PLANT: {"keep": {}, "under": {"entity": "cl.region.nuble"}}}),
    malformed(issue="latest"),
    malformed(issue={"known_at": None}),
    malformed(resample={"every": "fortnight", "agg": "sum"}),
    malformed(dimension={PLANT: "keep"}),
]
"""Queries the query model refuses for their shape."""


@pytest.mark.parametrize("document", SPEC_QUERIES)
def test_the_json_schema_accepts_every_form_of_a_query_that_the_spec_gives(
    document: dict[str, Any],
) -> None:
    Query.model_validate(document)

    assert conforms(document, Query.model_json_schema())


@pytest.mark.parametrize("document", MALFORMED)
def test_the_json_schema_refuses_a_query_that_the_query_model_refuses_for_its_shape(
    document: dict[str, Any],
) -> None:
    with pytest.raises(ValidationError):
        Query.model_validate(document)

    assert not conforms(document, Query.model_json_schema())


ANNOTATIONS = {"title", "description", "default", "$defs"}
"""The keywords that only describe."""


def conforms(instance: object, schema: dict[str, Any], root: dict[str, Any] | None = None) -> bool:
    """Whether `instance` conforms to `schema`, a JSON Schema with the keywords the query model's
    uses, whose `$ref`s point into `root`'s `$defs`."""
    root = schema if root is None else root

    def each(options: list[dict[str, Any]]) -> list[bool]:
        return [conforms(instance, option, root) for option in options]

    checks: dict[str, Callable[[Any], bool]] = {
        "$ref": lambda ref: conforms(instance, root["$defs"][ref.rsplit("/", 1)[-1]], root),
        "anyOf": lambda options: any(each(options)),
        "oneOf": lambda options: each(options).count(True) == 1,
        "const": lambda value: same(instance, value),
        "enum": lambda values: any(same(instance, value) for value in values),
        "type": lambda name: of_type(instance, name),
        "pattern": lambda pattern: (
            not isinstance(instance, str) or bool(re.search(pattern, instance))
        ),
        "minLength": lambda least: not isinstance(instance, str) or len(instance) >= least,
        "minItems": lambda least: not isinstance(instance, list) or len(instance) >= least,
        "items": lambda item: (
            not isinstance(instance, list) or all(conforms(value, item, root) for value in instance)
        ),
        "required": lambda names: (
            not isinstance(instance, dict) or all(name in instance for name in names)
        ),
        "properties": lambda properties: (
            not isinstance(instance, dict)
            or all(
                conforms(instance[name], property, root)
                for name, property in properties.items()
                if name in instance
            )
        ),
        "additionalProperties": lambda extra: (
            not isinstance(instance, dict)
            or all(
                extra is True or (extra is not False and conforms(value, extra, root))
                for name, value in instance.items()
                if name not in schema.get("properties", {})
            )
        ),
    }
    unknown = schema.keys() - checks.keys() - ANNOTATIONS
    assert not unknown, f"conforms doesn't check {sorted(unknown)}"
    return all(check(schema[keyword]) for keyword, check in checks.items() if keyword in schema)


def same(instance: object, value: object) -> bool:
    """Whether `instance` is the JSON value `value`: `true` isn't `1`."""
    return type(instance) is type(value) and instance == value


def of_type(instance: object, name: str) -> bool:
    """Whether `instance` is of the JSON type `name`."""
    if isinstance(instance, bool):
        return name == "boolean"
    types: dict[str, type | tuple[type, ...]] = {
        "integer": int,
        "number": (int, float),
        "string": str,
        "array": list,
        "object": dict,
        "null": type(None),
        "boolean": bool,
    }
    return isinstance(instance, types[name])
