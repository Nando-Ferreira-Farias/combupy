"""Points in each format of an answer of points: JSON, CSV, Arrow and Parquet, written a batch of
records at a time, as `combupy.timeseries.read_batches` reads them, so that the answer starts
arriving at once and never sits whole in memory.

`FORMATS` are the formats, each a `PointsFormat`, whose `response` streams the points that a
`BatchedResult` reads:

- JSON, the default: `Points`, its fields before its records;
- CSV: a row of the names, then a row for each record, with the `columns` map in the
  `Combupy-Columns` header (`COLUMNS_HEADER`);
- Arrow (an IPC stream) and Parquet, which need pyarrow (`combupy[arrow]`): a column for each name,
  of the type of its values, and the `columns` map in the schema's metadata. Parquet is written in
  row groups of `ROW_GROUP_SIZE` records.

To add a format, write a generator of the answer's parts from a `BatchedResult`, which reads it in
a `with` statement so that the read ends however the answer does, and add a `PointsFormat` that
writes with it to `FORMATS`.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from decimal import Context, Decimal
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import Field, WithJsonSchema
from starlette.responses import StreamingResponse

from combupy.json_values import json_value
from combupy.timeseries import BatchedResult
from combupy.timeseries.reads import INSTANT_COLUMNS
from combupy.web.formats import Format
from combupy.web.responses import JSON_MEDIA_TYPE, ResponseModel, json_body

if TYPE_CHECKING:
    import pyarrow as pa
    import pyarrow.parquet as pq

BATCH_SIZE = 1000
"""How many records an answer of points reads from the database, and writes, at a time."""

type ValueType = Annotated[
    Literal["float", "int", "numeric", "bool", "text"],
    Field(
        description="The type of a ticker's values: `float`, `int` (whole numbers), `numeric`"
        " (decimals, which keep every digit), `bool` or `text`."
    ),
]
"""`combupy.timeseries.ValueType`, with its description for the OpenAPI document, which a type
alias has only from a `Field`."""

type Cell = Annotated[
    Any,
    WithJsonSchema(
        {
            "type": ["string", "number", "boolean", "null"],
            "description": "A value of a record: see the records of the points a query reads.",
        }
    ),
]
"""A value of a record, as JSON writes it (see `Points.records`)."""


class Points(ResponseModel):
    """The points a query reads: a table of records, in the long format, or in the wide format if
    the query pivots dimensions."""

    # The records come last: the answer is streamed, and its other fields go first.

    ticker: str
    """The code of the ticker that was read."""
    time_zone: str
    """The query's time zone: the `tz` parameter, or the project's TIME_ZONE. The `ref_ts` and
    `issue_ts` of the records are in it."""
    value_type: ValueType
    """The type of the points' values: the ticker's, or what the query's last aggregation gives:
    `int` for `count`, and for `mean` `float`, or `numeric` on a `numeric` ticker."""
    names: list[str]
    """The names of the columns, in the order of each record's values. In the long format: one
    per dimension left, then `ref_ts`, `issue_ts` when every issue of a double-axis ticker is
    read, and `value`. In the wide format: one per dimension left that isn't pivoted, then
    `ref_ts` (and `issue_ts`), then a column per combination of the pivoted dimensions' values."""
    columns: dict[str, dict[str, str]]
    """In the wide format, the pivoted columns' dimension values: by column name, each pivoted
    dimension's value, by the dimension's name. A column is named after those values, joined by
    `|`. Empty in the long format."""
    records: list[list[Cell]]
    """Each row's values, in the order of `names`, sorted by the dimensions' values, then by
    `ref_ts` (and `issue_ts`). An entity dimension's value is the entity's key; `ref_ts` and
    `issue_ts` are ISO 8601 timestamps with the offset of `time_zone`. A point's value is a
    number, a string for a `numeric` value (to keep every digit) or for `text`, a boolean for
    `bool`, or null for no value, as is a pivoted column without a point in the row. A float's
    NaN and infinities are the strings `NaN`, `Infinity` and `-Infinity`."""

    @classmethod
    def without_records(cls, result: BatchedResult) -> Points:
        """The points of `result`, as the Python API reads them, but their records: what a
        streamed answer writes before them."""
        return cls(
            ticker=result.ticker.code,
            time_zone=result.time_zone,
            value_type=result.value_type,
            names=list(result.names),
            columns={name: dict(values) for name, values in result.columns.items()},
            records=[],
        )


@dataclass(frozen=True)
class PointsFormat(Format):
    """A format an answer of points is in, with how it writes them."""

    write: Callable[[BatchedResult], Iterator[bytes]] = field(kw_only=True)
    """The parts of the answer of the points a read gives, in this format. It ends the read with
    its last part, or when the answer is cut short."""

    def response(self, result: BatchedResult) -> StreamingResponse:
        """The answer of the points that `result` reads, in this format, streamed as they are
        read."""
        headers = {COLUMNS_HEADER: _columns(result)} if COLUMNS_HEADER in self.headers else None
        return StreamingResponse(self.write(result), media_type=self.media_type, headers=headers)


def _json_parts(result: BatchedResult) -> Iterator[bytes]:
    """The JSON of the `Points` that `result` reads, in parts, as `json_response` writes it: the
    fields before the records, then each batch of records. The read ends with the last part, or
    when the answer is cut short."""
    with result:
        head = json_body(Points.without_records(result), result.time_zone)
        yield head.removesuffix(b"]}")
        separator = b""
        for records in result:
            yield separator + json_body(records, result.time_zone)[1:-1]
            separator = b","
        yield b"]}"


def _csv_parts(result: BatchedResult) -> Iterator[bytes]:
    """The CSV of the points that `result` reads, in parts: the row of the names, then the rows of
    each batch of records. The read ends with the last part, or when the answer is cut short."""
    with result:
        sink = _Sink()
        rows = csv.writer(io.TextIOWrapper(sink, "utf-8", newline="", write_through=True))
        rows.writerow(result.names)
        yield sink.taken()
        for records in result:
            rows.writerows(_csv_record(record, result.time_zone) for record in records)
            yield sink.taken()


def _csv_record(record: Sequence[object], time_zone: str) -> list[object]:
    """A record's values as CSV writes them: as JSON does, but a boolean as `true` or `false`
    (None is an empty field)."""
    values = json_value(record, time_zone)
    assert isinstance(values, list)
    return [
        ("true" if value else "false") if isinstance(value, bool) else value for value in values
    ]


def _arrow_parts(result: BatchedResult) -> Iterator[bytes]:
    """The points that `result` reads as an Arrow IPC stream, in parts: a record batch for each
    batch of records. The read ends with the last part, or when the answer is cut short."""
    with result:
        import pyarrow as pa

        schema = _arrow_schema(result)
        sink = _Sink()
        with pa.ipc.new_stream(sink, schema) as stream:
            for records in result:
                stream.write_batch(_record_batch(schema, records))
                yield sink.taken()
        yield sink.taken()


ROW_GROUP_SIZE = 100 * BATCH_SIZE
"""How many records a row group of an answer in Parquet holds, the last one aside."""


def _parquet_parts(result: BatchedResult) -> Iterator[bytes]:
    """The points that `result` reads as a Parquet file, in parts: a row group of
    `ROW_GROUP_SIZE` records at a time, then the file's footer. The read ends with the last part,
    or when the answer is cut short."""
    with result:
        import pyarrow.parquet as pq

        schema = _arrow_schema(result)
        sink = _Sink()
        with pq.ParquetWriter(sink, schema) as file:
            group: list[pa.RecordBatch] = []
            for records in result:
                group.append(_record_batch(schema, records))
                if sum(batch.num_rows for batch in group) >= ROW_GROUP_SIZE:
                    _write_row_group(file, schema, group)
                    group = []
                    yield sink.taken()
            if group:
                _write_row_group(file, schema, group)
        yield sink.taken()  # The last row group, and the footer.


def _write_row_group(
    file: pq.ParquetWriter, schema: pa.Schema, batches: list[pa.RecordBatch]
) -> None:
    """Write `batches` to `file` as one row group."""
    import pyarrow as pa

    table = pa.Table.from_batches(batches, schema)
    file.write_table(table, row_group_size=table.num_rows)


def _arrow_schema(result: BatchedResult) -> pa.Schema:
    """The Arrow schema of the points that `result` reads: a dimension's column holds text, an
    instant's a timestamp in the query's time zone, and a value's the type of the values. Its
    metadata holds the `columns` map, as JSON."""
    import pyarrow as pa

    value_type = {
        "float": pa.float64(),
        "int": pa.int64(),
        "numeric": pa.decimal128(DECIMAL_DIGITS, DECIMAL_PLACES),
        "bool": pa.bool_(),
        "text": pa.string(),
    }[result.value_type]
    names = result.names
    # The dimensions' columns come before `ref_ts` (and `issue_ts`), and the values' after.
    first_value = 1 + max(names.index(name) for name in INSTANT_COLUMNS if name in names)

    def column_type(position: int, name: str) -> pa.DataType:
        if name in INSTANT_COLUMNS:
            return pa.timestamp("us", tz=result.time_zone)
        return value_type if position >= first_value else pa.string()

    fields = [pa.field(name, column_type(position, name)) for position, name in enumerate(names)]
    return pa.schema(fields, metadata={"columns": _columns(result)})


def _record_batch(schema: pa.Schema, records: Sequence[Sequence[object]]) -> pa.RecordBatch:
    """`records` as an Arrow record batch of `schema`."""
    import pyarrow as pa

    columns = list(zip(*records, strict=True)) if records else [() for _ in schema]
    arrays = [
        pa.array(
            [_decimal(value) for value in values] if pa.types.is_decimal(field.type) else values,
            type=field.type,
        )
        for values, field in zip(columns, schema, strict=True)
    ]
    return pa.record_batch(arrays, schema=schema)


DECIMAL_DIGITS = 38
"""How many digits a `numeric` value has in Arrow and Parquet: those of the widest decimal that
most tools read (`decimal128`)."""
DECIMAL_PLACES = 18
"""How many of a `numeric` value's digits in Arrow and Parquet come after the point."""

_PLACES = Decimal(1).scaleb(-DECIMAL_PLACES)
_ROUNDING = Context(prec=DECIMAL_DIGITS + 1)  # Room for a carry, as 9.99... rounds up to 10.


def _decimal(value: object) -> Decimal | None:
    """A `numeric` value as Arrow's decimal holds it: rounded to `DECIMAL_PLACES` places, or None
    when the decimal can't hold it: NaN, an infinity, or a value of more than `DECIMAL_DIGITS -
    DECIMAL_PLACES` digits before the point."""
    if not isinstance(value, Decimal) or not value.is_finite():
        return None
    whole_digits = DECIMAL_DIGITS - DECIMAL_PLACES
    if value.adjusted() >= whole_digits:
        return None
    rounded = value.quantize(_PLACES, context=_ROUNDING)
    return rounded if rounded.adjusted() < whole_digits else None


class _Sink(io.BytesIO):
    """Where a format's writer writes: it holds what it is given until it is taken."""

    def taken(self) -> bytes:
        """What it was given since it was last taken."""
        taken = self.getvalue()
        self.seek(0)
        self.truncate()
        return taken


def _columns(result: BatchedResult) -> str:
    """The `columns` map of `result` as JSON, in ASCII, as a header's value can hold it."""
    columns = {name: dict(values) for name, values in result.columns.items()}
    return json.dumps(columns, separators=(",", ":"))


COLUMNS_HEADER = "Combupy-Columns"
"""The header of an answer of points in CSV that holds the `columns` map, as JSON."""

JSON = PointsFormat("json", JSON_MEDIA_TYPE, write=_json_parts)
CSV = PointsFormat(
    "csv",
    "text/csv",
    description="The points as CSV (RFC 4180), in UTF-8: a row of `names`, then a row for each"
    " record. A value is written as JSON writes it, but a boolean is `true` or `false`, and no"
    f" value is an empty field. The {COLUMNS_HEADER} header holds the `columns` map, as JSON.",
    headers={
        COLUMNS_HEADER: "With CSV, the `columns` map of the points, as JSON (`{}` in the long"
        " format), since CSV has no place for it."
    },
    write=_csv_parts,
)
ARROW = PointsFormat(
    "arrow",
    "application/vnd.apache.arrow.stream",
    description="The points as an Arrow IPC stream: a column for each of `names`, and a record"
    " batch for each batch of records read. A dimension's column holds text, `ref_ts` and"
    " `issue_ts` are timestamps in microseconds in the query's time zone, and the values' columns"
    " have the type of `value_type`: `float64`, `int64`,"
    f" `decimal128({DECIMAL_DIGITS}, {DECIMAL_PLACES})` for `numeric`, `bool` or `string` for"
    f" `text`. A `numeric` value is rounded to {DECIMAL_PLACES} places, and one the decimal can't"
    f" hold, NaN, an infinity, or one of more than {DECIMAL_DIGITS - DECIMAL_PLACES} digits"
    " before the point, is null. The schema's metadata holds the `columns` map, as JSON, under"
    " `columns`.",
    package="pyarrow",
    extra="combupy[arrow]",
    write=_arrow_parts,
)
PARQUET = PointsFormat(
    "parquet",
    "application/vnd.apache.parquet",
    description="The points as a Parquet file, with the columns and the metadata of the Arrow"
    f" format, in row groups of {ROW_GROUP_SIZE:,} records (the last may hold fewer).",
    package="pyarrow",
    extra="combupy[arrow]",
    write=_parquet_parts,
)
FORMATS = (JSON, CSV, ARROW, PARQUET)
"""The formats an answer of points is in: JSON, the default, CSV, Arrow and Parquet."""
