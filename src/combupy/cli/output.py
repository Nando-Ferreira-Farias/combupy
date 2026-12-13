"""What commands print: values as JSON can hold them, for `--json` output.

Instants are ISO 8601 timestamps in the project's TIME_ZONE, with their offset. A period is
`{"from": ..., "to": ...}`, None (null) for an open end. Decimals are strings, so that they keep
every digit. A fact is an object of its fields, its validity period as `valid`.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from combupy.facts import Fact
from combupy.periods import Period


def json_value(value: object, time_zone: str) -> object:
    """`value` as JSON can hold it, its instants in `time_zone`."""
    if isinstance(value, Period):
        return {"from": json_value(value.start, time_zone), "to": json_value(value.end, time_zone)}
    if isinstance(value, datetime):
        return value.astimezone(ZoneInfo(time_zone)).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, Mapping):
        return {str(name): json_value(item, time_zone) for name, item in value.items()}
    if isinstance(value, list | tuple):
        return [json_value(item, time_zone) for item in value]
    return value


def fact_json(fact: Fact, time_zone: str) -> dict[str, object]:
    """A normalized fact as a JSON object: its fields, with its validity period as `valid` in
    place of `start` and `end`."""
    assert dataclasses.is_dataclass(fact)
    fields = {
        f.name: json_value(getattr(fact, f.name), time_zone)
        for f in dataclasses.fields(fact)
        if f.name not in ("start", "end")
    }
    return {**fields, "valid": json_value(fact.period, time_zone)}


def print_json(value: object) -> None:
    """Print a JSON value, indented."""
    print(json.dumps(value, indent=2, ensure_ascii=False))
