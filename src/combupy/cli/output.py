"""What commands print: values as text, and as JSON can hold them for `--json` output.

In JSON, values are written as `combupy.json_values.json_value` writes them, as the HTTP API does,
with instants in the project's TIME_ZONE. A fact is an object of its fields, its validity period
as `valid`.

In text, an instant at the start of a local day in TIME_ZONE is that day's date, as a data file
writes it, and any other instant is an ISO 8601 timestamp in TIME_ZONE. A period is
`[from, to)`, with `-∞` and `∞` for open ends.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from combupy.facts import Fact
from combupy.json_values import json_value
from combupy.periods import Period


def fact_json(fact: Fact, time_zone: str) -> dict[str, object]:
    """A normalized fact as a JSON object: its fields, with its validity period as `valid` in
    place of `start` and `end`."""
    return {
        **{name: json_value(value, time_zone) for name, value in fact_fields(fact).items()},
        "valid": json_value(fact.period, time_zone),
    }


def fact_fields(fact: Fact) -> dict[str, object]:
    """A fact's fields but its `start` and `end`, by name."""
    assert dataclasses.is_dataclass(fact)
    return {
        f.name: getattr(fact, f.name)
        for f in dataclasses.fields(fact)
        if f.name not in ("start", "end")
    }


def print_json(value: object) -> None:
    """Print a JSON value, indented."""
    print(json.dumps(value, indent=2, ensure_ascii=False))


def instant_text(value: datetime, time_zone: str) -> str:
    """An instant as text: the date of a local day's start in `time_zone`, else a timestamp."""
    local = value.astimezone(ZoneInfo(time_zone))
    if local.time() == time():
        return local.date().isoformat()
    return local.isoformat()


def period_text(period: Period, time_zone: str) -> str:
    """A period as text, `[from, to)`."""
    start = "-∞" if period.start is None else instant_text(period.start, time_zone)
    end = "∞" if period.end is None else instant_text(period.end, time_zone)
    return f"[{start}, {end})"


def value_text(value: object, time_zone: str) -> str:
    """A fact's value as text: text with spaces (or none) quoted, instants as `instant_text`."""
    if isinstance(value, datetime):
        return instant_text(value, time_zone)
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str) and (not value or any(char.isspace() for char in value)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def values_text(values: Mapping[str, object], time_zone: str) -> str:
    """Named values as text: `name=value`, separated by spaces."""
    return " ".join(f"{name}={value_text(value, time_zone)}" for name, value in values.items())


def shown_path(path: Path) -> Path:
    """`path` as a command shows it: from the working directory, when it lies within it."""
    try:
        return path.relative_to(Path.cwd())
    except ValueError:
        return path
