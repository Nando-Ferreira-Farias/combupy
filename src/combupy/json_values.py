"""Values as JSON holds them, as combupy writes them wherever it writes JSON: `combupy show --json`
and the other commands' JSON output, and the HTTP API's answers.

Instants are ISO 8601 timestamps in a time zone, with its offset, and dates ISO dates. A period is
`{"from": ..., "to": ...}`, None (null) for an open end. Decimals are strings, so that they keep
every digit. JSON has no NaN or infinities, so a float's are the strings `NaN`, `Infinity` and
`-Infinity`, as a decimal's are, and as Python's `float` reads them back.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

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
    if isinstance(value, float) and not math.isfinite(value):
        return "NaN" if math.isnan(value) else ("Infinity" if value > 0 else "-Infinity")
    if isinstance(value, Mapping):
        return {str(name): json_value(item, time_zone) for name, item in value.items()}
    if isinstance(value, list | tuple):
        return [json_value(item, time_zone) for item in value]
    return value
