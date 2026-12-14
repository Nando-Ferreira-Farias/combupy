"""The ticker files in `combupy validate` and `combupy apply`: whether a command covers them, and
how `apply` shows their plan.

In `apply --json`, the ticker plan is `{"creates", "updates", "added_dimensions", "deletes"}`, each
a list in the order of the ticker codes:

- a created ticker is its definition, as the ticker files write it: `code`, `name`,
  `description`, `unit`, `value_type`, `time_axis_mode`, `data_table`, and `dimensions`, each
  `{"name", "kind", "entity_type"}` (`entity_type` null for a value dimension);
- an update is `{"code", "changes"}`, where `changes` gives each changed field's `{"old", "new"}`
  by name;
- an added dimension is `{"ticker", "name", "kind", "entity_type", "default"}` (`default` null
  when the files give none);
- a deleted ticker is its definition, with `series` and `points`, the counts of what goes with it.

In text, the plan is a line `tickers: <counts>` (or `nothing to change`), then a line per entry:
`+` a ticker created or a dimension added, `~` a ticker's fields updated, `-` a ticker deleted.

Nothing here imports `combupy.timeseries` (which needs `combupy[timeseries]`) at import time, so
that every command still runs without it while time series are off.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from combupy.cli.base import CommandError
from combupy.cli.output import shown_path, value_text
from combupy.conf import Settings
from combupy.data_contract import has_ticker_files
from combupy.text import listed

if TYPE_CHECKING:
    from combupy.timeseries.definitions import Dimension, Ticker
    from combupy.timeseries.ticker_plan import TickerPlan, TickerPlanEntry


def ticker_files(folders: Sequence[Path], settings: Settings) -> Path | None:
    """The data folder, as a command shows it, if a command given the dataset `folders` covers
    its ticker files: when it is given no folder and DATA_DIR holds ticker files.

    Raises `CommandError` if it does while time series are off.
    """
    if folders or not has_ticker_files(settings.DATA_DIR):
        return None
    shown = shown_path(settings.DATA_DIR)
    if not settings.TIMESERIES:
        raise CommandError(
            f"{shown} holds ticker files, but time series are off: turn TIMESERIES on (then run"
            " migrate), or remove them"
        )
    return shown


TICKER_OPS = {
    "create": "creates",
    "update": "updates",
    "add_dimension": "added_dimensions",
    "delete": "deletes",
}
"""The ticker plan's entries of each op, as its JSON object names them."""


def ticker_plan_json(plan: TickerPlan) -> dict[str, list[object]]:
    """The ticker plan as a JSON object: its entries by op."""
    entries: dict[str, list[object]] = {name: [] for name in TICKER_OPS.values()}
    for entry in plan.entries:
        entries[TICKER_OPS[entry.op]].append(ticker_entry_json(entry))
    return entries


def ticker_entry_json(entry: TickerPlanEntry) -> dict[str, object]:
    """A ticker plan entry as a JSON object."""
    match entry.op:
        case "create":
            return ticker_json(entry.ticker)
        case "update":
            return {
                "code": entry.code,
                "changes": {
                    name: {"old": old, "new": new} for name, (old, new) in entry.changes.items()
                },
            }
        case "add_dimension":
            return {
                "ticker": entry.code,
                **dimension_json(entry.dimension),
                "default": entry.default,
            }
        case "delete":
            counts = entry.counts
            return {**ticker_json(entry.ticker), "series": counts.series, "points": counts.points}


def ticker_json(ticker: Ticker) -> dict[str, object]:
    """A ticker's definition as a JSON object, its fields as the ticker files write them."""
    return {
        "code": ticker.code,
        "name": ticker.name,
        "description": ticker.description,
        "unit": ticker.unit,
        "value_type": ticker.value_type,
        "time_axis_mode": ticker.time_axis_mode,
        "data_table": ticker.data_table,
        "dimensions": [dimension_json(dimension) for dimension in ticker.dimensions],
    }


def dimension_json(dimension: Dimension) -> dict[str, object]:
    """A dimension as a JSON object: its name, kind and entity type (null for a value one)."""
    entity_type = getattr(dimension, "entity_type_code", None)
    return {"name": dimension.name, "kind": dimension.kind, "entity_type": entity_type}


TICKER_SIGNS = {"create": "+", "update": "~", "add_dimension": "+", "delete": "-"}
"""How a line of the text output marks each op of the ticker plan."""


def print_ticker_plan(plan: TickerPlan) -> None:
    """Print the ticker plan: a line of counts, then a line per entry."""
    print(f"tickers: {ticker_summary(plan)}")
    for entry in plan.entries:
        print(f"  {TICKER_SIGNS[entry.op]} {entry.code}  {ticker_entry_text(entry)}")


def ticker_summary(plan: TickerPlan) -> str:
    """What the ticker plan does, counted."""
    parts = []
    for op, one, many in (
        ("create", "create", "creates"),
        ("update", "update", "updates"),
        ("add_dimension", "dimension added", "dimensions added"),
        ("delete", "delete", "deletes"),
    ):
        count = sum(entry.op == op for entry in plan.entries)
        if count:
            parts.append(f"{count} {one if count == 1 else many}")
    return ", ".join(parts) or "nothing to change"


def ticker_entry_text(entry: TickerPlanEntry) -> str:
    """What a ticker plan entry does, after its sign and ticker code."""
    match entry.op:
        case "create":
            return ticker_text(entry.ticker)
        case "update":
            return ", ".join(
                f"{name}: {value_text(old, 'UTC')} → {value_text(new, 'UTC')}"
                for name, (old, new) in entry.changes.items()
            )
        case "add_dimension":
            default = "no default" if entry.default is None else f"default {entry.default}"
            return f"dimension {dimension_text(entry.dimension)}, {default}"
        case "delete":
            points = entry.counts.points
            return (
                f"{labels_text(entry.ticker)}, with {entry.counts.series} series and {points}"
                f" point{'' if points == 1 else 's'}"
            )


def ticker_text(ticker: Ticker) -> str:
    """A ticker's definition as a sentence: its name and unit, its kind of point, its data table
    and its dimensions."""
    text = (
        f"{labels_text(ticker)}: {ticker.value_type} points on a {ticker.time_axis_mode} axis in"
        f" {ticker.data_table}"
    )
    if ticker.dimensions:
        text += ", by " + listed([dimension_text(dimension) for dimension in ticker.dimensions])
    return text


def labels_text(ticker: Ticker) -> str:
    """A ticker's name, and its unit if it has one."""
    return f"{ticker.name} ({ticker.unit})" if ticker.unit else ticker.name


def dimension_text(dimension: Dimension) -> str:
    """A dimension as text: its name, and an entity dimension's entity type."""
    entity_type = getattr(dimension, "entity_type_code", None)
    return dimension.name if entity_type is None else f"{dimension.name} ({entity_type})"
