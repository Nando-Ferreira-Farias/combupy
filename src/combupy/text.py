"""Wording that messages share."""

from __future__ import annotations

from collections.abc import Sequence


def listed(items: Sequence[str], conjunction: str = "and") -> str:
    """`items` as a list in a sentence: `a`, `a and b`, `a, b and c`."""
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} {conjunction} {items[-1]}"
