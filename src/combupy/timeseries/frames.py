"""pandas and polars DataFrames, in and out: frames of points to write, read as rows of values,
and tables of values, such as query results, as frames.

pandas and polars are the user's to install, and combupy imports neither until a call needs it:
`is_frame` recognises a frame without importing anything, since a frame can't exist unless its
package was imported, and `pandas_frame` and `polars_frame` import theirs, raising
`ModuleNotFoundError` with a message that names it when it is missing.
"""

from __future__ import annotations

import sys
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Literal, TypeGuard

from combupy.timeseries.definitions import ValueType

if TYPE_CHECKING:
    import pandas
    import polars

type DataFrame = pandas.DataFrame | polars.DataFrame
"""A pandas or a polars DataFrame."""

type ColumnType = ValueType | Literal["instant"]
"""The type of a column's values: a value type, or `instant` for instants, such as `ref_ts`."""


def is_frame(value: object) -> TypeGuard[DataFrame]:
    """Whether `value` is a pandas or a polars DataFrame."""
    return _is_pandas(value) or _is_polars(value)


def column_names(frame: DataFrame) -> list[object]:
    """The names of `frame`'s columns, in order."""
    return list(frame.columns)


def rows(frame: DataFrame, names: Sequence[str]) -> Iterator[tuple[object, ...]]:
    """The values of each of `frame`'s rows in its columns `names`, in that order, as Python
    values. Missing values are None: pandas' NaN, NaT and NA, and polars' nulls and NaN."""
    if _is_polars(frame):
        import polars.selectors

        selected = frame.select(names).with_columns(polars.selectors.float().fill_nan(None))
        return selected.iter_rows()
    if _is_pandas(frame):
        chosen = frame[list(names)]
        # As objects, the values are Python values, numpy's integers included.
        cleaned = chosen.astype(object).where(chosen.notna(), None)
        return cleaned.itertuples(index=False, name=None)
    raise TypeError(f"{type(frame).__name__} is not a pandas or a polars DataFrame")


def _is_pandas(value: object) -> TypeGuard[pandas.DataFrame]:
    package = sys.modules.get("pandas")
    return package is not None and isinstance(value, package.DataFrame)


def _is_polars(value: object) -> TypeGuard[polars.DataFrame]:
    package = sys.modules.get("polars")
    return package is not None and isinstance(value, package.DataFrame)


@dataclass(frozen=True)
class Column:
    """A column of a table of values: its name, the type of its values, and its values, of
    which None is missing."""

    name: str
    type: ColumnType
    values: Sequence[object]


def column_type(values: Iterable[object]) -> ColumnType | None:
    """The type of `values`, as Python values, by the first that isn't None, or None if every
    value is."""
    for value in values:
        match value:
            case None:
                continue
            case bool():
                return "bool"
            case int():
                return "int"
            case float():
                return "float"
            case Decimal():
                return "numeric"
            case datetime():
                return "instant"
            case _:
                return "text"
    return None


_PANDAS_DTYPES: dict[ColumnType, str] = {
    "float": "float64",
    "int": "Int64",
    "numeric": "object",
    "bool": "boolean",
    "text": "str",
}


def pandas_frame(columns: Sequence[Column], time_zone: str) -> pandas.DataFrame:
    """A pandas DataFrame of `columns`, with instants in `time_zone`.

    The column types are float64, Int64, object (of Decimals), boolean, str and
    datetime64[us, `time_zone`], so that missing values stay missing (NaN, NA or NaT)."""
    try:
        import pandas as pd
    except ImportError:
        raise _missing("pandas") from None
    dtypes = _PANDAS_DTYPES | {"instant": f"datetime64[us, {time_zone}]"}
    return pd.DataFrame(
        {
            column.name: pd.Series(list(column.values), dtype=dtypes[column.type])
            for column in columns
        }
    )


def polars_frame(columns: Sequence[Column], time_zone: str) -> polars.DataFrame:
    """A polars DataFrame of `columns`, with instants in `time_zone`.

    The column types are Float64, Int64, Decimal, Boolean, String and Datetime("us",
    `time_zone`)."""
    try:
        import polars as pl
    except ImportError:
        raise _missing("polars") from None
    dtypes: dict[ColumnType, pl.DataType] = {
        "float": pl.Float64(),
        "int": pl.Int64(),
        "numeric": pl.Decimal(),
        "bool": pl.Boolean(),
        "text": pl.String(),
        "instant": pl.Datetime("us", time_zone),
    }

    def series(column: Column) -> pl.Series:
        values = list(column.values)
        if column.type == "numeric" and any(value is not None for value in values):
            # polars infers the scale that the Decimals need.
            return pl.Series(column.name, values)
        return pl.Series(column.name, values, dtype=dtypes[column.type])

    return pl.DataFrame([series(column) for column in columns])


def _missing(package: str) -> ModuleNotFoundError:
    return ModuleNotFoundError(
        f"a {package} DataFrame needs {package}, which is missing: install {package}",
        name=package,
    )
