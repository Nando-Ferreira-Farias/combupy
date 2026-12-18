"""Points as CSV, Arrow or Parquet: an API caller asks a route that answers points for another
format than JSON, with the `format` parameter or the `Accept` header, and decodes from the answer
the points that the JSON answer holds, the `columns` map of a pivoted result included.

The story is the values route's (`test_api_values`): the hourly generation of sites S and T of the
test project (`FPOWERGEN`), at 00:00 and 01:00 on January 1 and 2, 2026, and site S's solar
forecast (`FSOLARFC`), run at 06:00 on January 1, 2 and 3. Plain dates are local days in
America/Santiago, the demo project's TIME_ZONE.
"""

from __future__ import annotations

import csv
import io
import json
import math
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx2
import pyarrow as pa
import pyarrow.ipc
import pyarrow.parquet as pq
import pytest
from starlette.testclient import TestClient

from combupy.registry import Registry
from combupy.timeseries import EntityDimension, Ticker, ValueType, create_ticker, write_points
from combupy.web import get_asgi_application
from tests.support import Project
from tests.test_api_cors import DASHBOARD, allowed, cors_headers
from tests.test_api_streaming import (
    BATCH,
    DIESEL_OF_SITE_S,
    FPOWERGEN,
    QUERIES,
    SITE_S_BY_FUEL,
    SIX_HOURS,
    hourly,
    one_connection,
)
from tests.test_api_tickers import series_id
from tests.test_api_values import SCENARIOS, api, generation, python
from tests.test_points import GENERATION, SANTIAGO, at, point
from tests.testproject.models import Site

# The fixtures, imported for pytest to find here.
__all__ = ["allowed", "api", "generation", "hourly", "one_connection"]

FORMATS = ["csv", "arrow", "parquet"]
"""The formats of points other than JSON."""

MEDIA_TYPES = {
    "csv": "text/csv; charset=utf-8",
    "arrow": "application/vnd.apache.arrow.stream",
    "parquet": "application/vnd.apache.parquet",
}
"""The media type of each format other than JSON, as an answer's `Content-Type` names it."""


def asked(
    client: TestClient, code: str, body: dict[str, Any], **parameters: str
) -> httpx2.Response:
    """The successful answer of the values route to the query `body` of the ticker `code`, with
    the query string `parameters`."""
    response = client.post(f"/api/tickers/{code}/values", params=parameters, json=body)
    assert response.status_code == 200, response.text
    return response


def csv_text(value: object) -> str:
    """A value of a JSON answer's records, as a CSV answer writes it: as JSON writes it, but a
    boolean as `true` or `false`, and no value as an empty field."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def from_csv(response: httpx2.Response) -> dict[str, Any]:
    """The names, columns and records of a CSV answer, each record's values as JSON writes them
    in text (see `csv_text`)."""
    rows = list(csv.reader(io.StringIO(response.text, newline="")))
    return {
        "names": rows[0],
        "columns": json.loads(response.headers["combupy-columns"]),
        "records": rows[1:],
    }


def as_csv(answer: dict[str, Any]) -> dict[str, Any]:
    """The names, columns and records of a JSON answer, as `from_csv` reads a CSV answer."""
    return {
        "names": answer["names"],
        "columns": answer["columns"],
        "records": [[csv_text(value) for value in record] for record in answer["records"]],
    }


def from_arrow(table: pa.Table) -> dict[str, Any]:
    """The names, columns and records of an answer in Arrow or Parquet, read as `table`, each
    record's values as JSON writes them."""
    metadata = table.schema.metadata or {}
    return {
        "names": table.column_names,
        "columns": json.loads(metadata[b"columns"]),
        "records": [[arrow_cell(value) for value in row.values()] for row in table.to_pylist()],
    }


def arrow_cell(value: object) -> object:
    """A value read from Arrow, as JSON writes it."""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        return "NaN" if math.isnan(value) else ("Infinity" if value > 0 else "-Infinity")
    return value


def as_arrow(answer: dict[str, Any]) -> dict[str, Any]:
    """The names, columns and records of a JSON answer, as `from_arrow` reads an answer in Arrow
    or Parquet."""
    return {key: answer[key] for key in ("names", "columns", "records")}


def from_arrow_stream(response: httpx2.Response) -> dict[str, Any]:
    """The names, columns and records of an answer in Arrow, as `from_arrow` reads them."""
    return from_arrow(pa.ipc.open_stream(response.content).read_all())


def parquet_file(response: httpx2.Response) -> pq.ParquetFile:
    """The Parquet file of an answer in Parquet."""
    return pq.ParquetFile(io.BytesIO(response.read()))


def from_parquet(response: httpx2.Response) -> dict[str, Any]:
    """The names, columns and records of an answer in Parquet, as `from_arrow` reads them."""
    # Read without threads: pyarrow 26 sometimes aborts at exit after a threaded read.
    return from_arrow(parquet_file(response).read(use_threads=False))


@pytest.mark.parametrize(("code", "body"), SCENARIOS.values(), ids=SCENARIOS.keys())
def test_a_csv_answer_holds_the_points_of_the_json_answer(
    api: TestClient, code: str, body: dict[str, Any]
) -> None:
    answer = asked(api, code, body).json()

    response = asked(api, code, body, format="csv")

    assert response.headers["content-type"] == MEDIA_TYPES["csv"]
    assert from_csv(response) == as_csv(answer)
    assert len(from_csv(response)["records"]) == len(answer["records"]) > 0


@pytest.mark.parametrize(("code", "body"), SCENARIOS.values(), ids=SCENARIOS.keys())
def test_an_arrow_answer_holds_the_points_of_the_json_answer(
    api: TestClient, code: str, body: dict[str, Any]
) -> None:
    answer = asked(api, code, body).json()

    response = asked(api, code, body, format="arrow")

    assert response.headers["content-type"] == MEDIA_TYPES["arrow"]
    assert from_arrow_stream(response) == as_arrow(answer)


@pytest.mark.parametrize(("code", "body"), SCENARIOS.values(), ids=SCENARIOS.keys())
def test_a_parquet_answer_holds_the_points_of_the_json_answer(
    api: TestClient, code: str, body: dict[str, Any]
) -> None:
    answer = asked(api, code, body).json()

    response = asked(api, code, body, format="parquet")

    assert response.headers["content-type"] == MEDIA_TYPES["parquet"]
    assert from_parquet(response) == as_arrow(answer)


@pytest.fixture
def hours(hourly: None, client: TestClient) -> TestClient:
    """A client of the demo project's application, built with time series on, once sites S's and
    T's hourly generation over 25 days is written (`test_api_streaming.hourly`)."""
    return client


def decoded(response: httpx2.Response) -> dict[str, Any]:
    """The names, columns and records of an answer in any format, as `from_csv` reads CSV and
    `from_arrow` Arrow and Parquet."""
    media_type = response.headers["content-type"]
    if media_type == "application/json":
        answer: dict[str, Any] = response.json()
        return {key: answer[key] for key in ("names", "columns", "records")}
    return {
        MEDIA_TYPES["csv"]: from_csv,
        MEDIA_TYPES["arrow"]: from_arrow_stream,
        MEDIA_TYPES["parquet"]: from_parquet,
    }[media_type](response)


EXPECTED = {"csv": as_csv, "arrow": as_arrow, "parquet": as_arrow}
"""How each format's answer holds a JSON answer's points, as `decoded` reads it."""


@pytest.mark.parametrize("format", ["csv", "arrow"])
@pytest.mark.parametrize("body", QUERIES.values(), ids=QUERIES.keys())
def test_a_range_larger_than_a_batch_arrives_in_parts_in_csv_and_arrow(
    hours: TestClient, format: str, body: dict[str, Any]
) -> None:
    with hours.stream("POST", FPOWERGEN, params={"format": format}, json=body) as response:
        parts = list(response.iter_raw())

    assert response.status_code == 200
    assert "content-length" not in response.headers  # Its length isn't known when it starts.
    assert len(parts) > 2
    found = decoded(httpx2.Response(200, headers=response.headers, content=b"".join(parts)))
    assert len(found["records"]) > BATCH
    assert found == EXPECTED[format](python("FPOWERGEN", body))


def row_groups(response: httpx2.Response) -> list[int]:
    """How many records each row group of an answer in Parquet holds."""
    metadata = parquet_file(response).metadata
    return [metadata.row_group(group).num_rows for group in range(metadata.num_row_groups)]


ROW_GROUP = 100_000
"""How many records a row group of an answer in Parquet holds, the last one aside, as the HTTP
API's topic guide says."""


@pytest.fixture
def more_hours_than_a_row_group(timeseries: str, project_data: Registry) -> None:
    """Site S's hourly generation from coal over 100,500 hours, from January 1, 2026: more
    records than a row group of Parquet holds."""
    create_ticker(GENERATION)
    start = datetime(2026, 1, 1, tzinfo=SANTIAGO).astimezone(UTC)  # An hour is 3600 s in UTC.
    write_points(
        "FPOWERGEN",
        [
            point("cl.site.s", "coal", start + timedelta(hours=hour), float(hour))
            for hour in range(ROW_GROUP + 500)
        ],
    )


@pytest.mark.usefixtures("more_hours_than_a_row_group")
def test_a_parquet_answer_arrives_a_row_group_of_many_batches_at_a_time(
    client: TestClient,
) -> None:
    body = QUERIES["long"]
    with client.stream("POST", FPOWERGEN, params={"format": "parquet"}, json=body) as response:
        parts = list(response.iter_raw())
    answer = httpx2.Response(200, headers=response.headers, content=b"".join(parts))

    assert row_groups(answer) == [ROW_GROUP, 500]
    assert len(parts) == 2  # The last row group comes with the file's footer.
    assert from_parquet(answer) == as_arrow(python("FPOWERGEN", body))


@pytest.mark.usefixtures("hourly")
@pytest.mark.filterwarnings("error")  # Such as psycopg's, for a cursor left to the collector.
@pytest.mark.parametrize("format", MEDIA_TYPES)
def test_an_answer_in_each_format_gives_its_connection_back_however_it_ends(
    one_connection: TestClient, format: str
) -> None:
    client = one_connection
    asked = {"format": format}
    finished = client.post(FPOWERGEN, params=SIX_HOURS | asked, json=DIESEL_OF_SITE_S)
    refused = client.post(FPOWERGEN, params=asked, json=DIESEL_OF_SITE_S)  # Over the cap.
    with client.stream(
        "POST", FPOWERGEN, params=SIX_HOURS | asked, json=SITE_S_BY_FUEL
    ) as response:
        next(response.iter_raw())  # The caller hangs up after the first part.

    after = client.post(FPOWERGEN, params=SIX_HOURS | asked, json=DIESEL_OF_SITE_S)

    assert [finished.status_code, refused.status_code, after.status_code] == [200, 413, 200]


def of_type(value_type: ValueType) -> Ticker:
    """A ticker of sites' values of `value_type`."""
    return Ticker(
        f"F{value_type.upper()}",
        f"Sites' {value_type} values",
        value_type=value_type,
        time_axis_mode="single",
        data_table=f"{value_type}_values",
        dimensions=[EntityDimension("power_plant", Site)],
    )


VALUES: dict[ValueType, tuple[object, object, object]] = {
    "float": (float("nan"), float("inf"), float("-inf")),
    "int": (2**62, -1, None),
    "numeric": (
        Decimal("1.5"),
        Decimal("-12345678901234567890.123456789012345678"),  # 20 digits, then 18.
        None,
    ),
    "bool": (True, False, None),
    "text": ('one, "two"\nthree', "Ñuble, Łódź", ""),
}
"""Values of each value type: site S's at 00:00 and 01:00 on January 1, and site T's at 00:00."""


@pytest.fixture
def typed(generation: None) -> None:
    """A ticker of each value type, holding its `VALUES`."""
    for value_type, (first, second, third) in VALUES.items():
        create_ticker(of_type(value_type))
        write_points(
            of_type(value_type).code,
            [
                {"power_plant": "cl.site.s", "ref_ts": at(1, 0), "value": first},
                {"power_plant": "cl.site.s", "ref_ts": at(1, 1), "value": second},
                {"power_plant": "cl.site.t", "ref_ts": at(1, 0), "value": third},
            ],
        )


SHAPES = {
    "long": {"dimensions": {"power_plant": "keep"}},
    "wide": {"dimensions": {"power_plant": "pivot"}},  # Site T has no point at 01:00.
}


@pytest.mark.usefixtures("typed")
@pytest.mark.parametrize("format", FORMATS)
@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("value_type", VALUES)
def test_each_value_type_is_answered_in_each_format_as_in_json(
    api: TestClient, value_type: ValueType, shape: str, format: str
) -> None:
    code = of_type(value_type).code
    answer = asked(api, code, SHAPES[shape]).json()

    response = asked(api, code, SHAPES[shape], format=format)

    assert answer["value_type"] == value_type
    assert decoded(response) == EXPECTED[format](answer)


@pytest.mark.usefixtures("typed")
@pytest.mark.parametrize("format", ["arrow", "parquet"])
def test_a_numeric_value_is_text_with_every_digit_as_json_writes_it(
    api: TestClient, format: str
) -> None:
    written = [
        Decimal("0.333333333333333333333333"),  # More than 18 places.
        Decimal("2.0000000000000000005"),
        Decimal("99999999999999999999.9999999999999999999"),
        Decimal("100000000000000000000"),  # 10**20.
        Decimal("-123456789012345678901234567890.5"),
        Decimal("NaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
    ]
    write_points(
        "FNUMERIC",
        [
            {"power_plant": "cl.site.t", "ref_ts": at(2, hour), "value": value}
            for hour, value in enumerate(written)
        ],
    )
    body = {"dimensions": {"power_plant": "cl.site.t"}}
    january_2 = {"from": "2026-01-02"}
    in_json = asked(api, "FNUMERIC", body, **january_2).json()

    answer = asked(api, "FNUMERIC", body, format=format, **january_2)

    assert decoded(answer) == as_arrow(in_json)
    assert [record[-1] for record in decoded(answer)["records"]] == [
        "0.333333333333333333333333",
        "2.0000000000000000005",
        "99999999999999999999.9999999999999999999",
        "100000000000000000000",
        "-123456789012345678901234567890.5",
        "NaN",
        "Infinity",
        "-Infinity",
    ]


@pytest.mark.usefixtures("typed")
@pytest.mark.parametrize("format", ["arrow", "parquet"])
@pytest.mark.parametrize(
    ("value_type", "arrow_type"),
    [
        ("float", pa.float64()),
        ("int", pa.int64()),
        ("numeric", pa.string()),
        ("bool", pa.bool_()),
        ("text", pa.string()),
    ],
)
def test_each_column_has_the_type_of_its_values_and_ref_ts_the_query_s_time_zone(
    api: TestClient, format: str, value_type: ValueType, arrow_type: pa.DataType
) -> None:
    code = of_type(value_type).code

    long = asked(api, code, SHAPES["long"], format=format, tz="Asia/Tokyo")
    wide = asked(api, code, SHAPES["wide"], format=format)

    assert schema(long) == pa.schema(
        [
            pa.field("power_plant", pa.string()),
            pa.field("ref_ts", pa.timestamp("us", tz="Asia/Tokyo")),
            pa.field("value", arrow_type),
        ]
    )
    assert schema(wide) == pa.schema(
        [
            pa.field("ref_ts", pa.timestamp("us", tz="America/Santiago")),
            pa.field("cl.site.s", arrow_type),
            pa.field("cl.site.t", arrow_type),
        ]
    )
    assert decoded(long)["records"][0][1] == "2026-01-01T12:00:00+09:00"


def schema(response: httpx2.Response) -> pa.Schema:
    """The schema of an answer in Arrow or Parquet, without its metadata."""
    if response.headers["content-type"] == MEDIA_TYPES["arrow"]:
        found = pa.ipc.open_stream(response.content).schema
    else:
        found = parquet_file(response).schema_arrow
    return found.remove_metadata()


@pytest.mark.parametrize("format", FORMATS)
@pytest.mark.parametrize("code", ["FPOWERGEN", "FSOLARFC"])
def test_a_query_that_reads_no_points_answers_their_names_and_no_records_in_each_format(
    api: TestClient, format: str, code: str
) -> None:
    body = SCENARIOS["pivot" if code == "FPOWERGEN" else "every issue"][1]
    answer = asked(api, code, body, **{"from": "2027-01-01"}).json()

    response = asked(api, code, body, format=format, **{"from": "2027-01-01"})

    assert answer["records"] == []
    assert decoded(response) == EXPECTED[format](answer)


CONTENT_TYPES = {"json": "application/json", **MEDIA_TYPES}
"""The media type of an answer in each format, as its `Content-Type` names it."""

ACCEPTED = {
    "application/json": "json",
    "text/csv": "csv",
    "application/vnd.apache.arrow.stream": "arrow",
    "application/vnd.apache.parquet": "parquet",
    "*/*": "json",
    "text/*": "csv",
    "application/*": "json",
    "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8": "json",  # A browser's.
    "Text/CSV; charset=utf-8": "csv",
    "application/json;q=0.5, text/csv": "csv",
    "text/csv;q=0.5, application/vnd.apache.parquet;q=0.6": "parquet",
    "application/vnd.apache.parquet, text/csv": "parquet",  # The first of equals.
    "*/*, text/csv": "csv",  # The more specific of equals.
    "text/csv;q=0, */*": "json",
    "application/json;q=0, text/csv;q=0.001": "csv",
    "text/csv;q=high, application/json;q=0.5": "json",  # An unreadable q accepts nothing.
}
"""`Accept` headers, each with the format it chooses."""


@pytest.mark.parametrize(("accept", "format"), ACCEPTED.items())
def test_the_accept_header_chooses_the_format(api: TestClient, accept: str, format: str) -> None:
    response = api.post(FPOWERGEN, json=DIESEL_OF_SITE_S, headers={"Accept": accept})

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == CONTENT_TYPES[format]


@pytest.mark.parametrize(
    ("format", "accept"),
    [("json", "text/csv"), ("parquet", "application/json"), ("csv", "application/xml")],
)
def test_the_format_parameter_overrides_the_accept_header(
    api: TestClient, format: str, accept: str
) -> None:
    response = api.post(
        FPOWERGEN,
        params={"format": format},
        json=DIESEL_OF_SITE_S,
        headers={"Accept": accept},
    )

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == CONTENT_TYPES[format]


SUPPORTED = (
    "application/json, text/csv, application/vnd.apache.arrow.stream or"
    " application/vnd.apache.parquet"
)


@pytest.mark.parametrize(
    ("asked_for", "problem"),
    [
        (
            {"params": {"format": "xml"}},
            {
                "detail": "the format 'xml' isn't supported: ask for json, csv, arrow or parquet",
                "errors": [
                    {
                        "detail": "format: 'xml' is not json, csv, arrow or parquet",
                        "parameter": "format",
                    }
                ],
            },
        ),
        (
            {"params": {"format": "CSV"}, "headers": {"Accept": "text/csv"}},
            {
                "detail": "the format 'CSV' isn't supported: ask for json, csv, arrow or parquet",
                "errors": [
                    {
                        "detail": "format: 'CSV' is not json, csv, arrow or parquet",
                        "parameter": "format",
                    }
                ],
            },
        ),
        *(
            (
                {"headers": {"Accept": accept}},
                {
                    "detail": f"the Accept header asks for no supported media type: ask for"
                    f" {SUPPORTED}",
                    "errors": [
                        {
                            "detail": f"the Accept header asks for no supported media type: ask"
                            f" for {SUPPORTED}"
                        }
                    ],
                },
            )
            for accept in ["application/xml", "text/csv;q=0, application/*;q=0", "image/*"]
        ),
    ],
)
def test_an_unsupported_format_is_not_acceptable_naming_the_supported_ones(
    api: TestClient, asked_for: dict[str, Any], problem: dict[str, Any]
) -> None:
    response = api.post(FPOWERGEN, json=DIESEL_OF_SITE_S, **asked_for)

    assert response.status_code == 406
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json() == {
        "type": "about:blank",
        "title": "Not Acceptable",
        "status": 406,
        **problem,
    }


JSON_ONLY = ["/api/tickers", "/api/entity-types/site/entities", "/api/datasets"]
"""Routes that answer only JSON, of the time series' and the registry's."""


@pytest.mark.parametrize("path", JSON_ONLY)
@pytest.mark.parametrize(
    ("asked_for", "problem"),
    [
        (
            {"params": {"format": "csv"}},
            {
                "detail": "the format 'csv' isn't supported: ask for json",
                "errors": [{"detail": "format: 'csv' is not json", "parameter": "format"}],
            },
        ),
        (
            {"headers": {"Accept": "text/csv"}},
            {
                "detail": "the Accept header asks for no supported media type: ask for"
                " application/json",
                "errors": [
                    {
                        "detail": "the Accept header asks for no supported media type: ask for"
                        " application/json"
                    }
                ],
            },
        ),
    ],
)
def test_a_json_only_route_refuses_another_format_naming_json(
    api: TestClient, path: str, asked_for: dict[str, Any], problem: dict[str, Any]
) -> None:
    response = api.get(path, **asked_for)

    assert response.status_code == 406
    assert response.json() == {
        "type": "about:blank",
        "title": "Not Acceptable",
        "status": 406,
        **problem,
    }


@pytest.mark.parametrize("path", JSON_ONLY)
def test_a_json_only_route_answers_json_asked_for_by_name_or_media_type(
    api: TestClient, path: str
) -> None:
    by_name = api.get(path, params={"format": "json"})
    by_media_type = api.get(path, headers={"Accept": "text/html, application/json;q=0.5"})

    assert by_name.status_code == by_media_type.status_code == 200
    assert by_name.json() == by_media_type.json() == api.get(path).json()


def test_a_request_s_other_problems_come_before_its_format(api: TestClient) -> None:
    unknown = api.get("/api/entities/999999", params={"format": "csv"})
    malformed = api.get("/api/tickers", params={"limit": "0", "format": "csv"})

    assert (unknown.status_code, malformed.status_code) == (404, 400)


@pytest.mark.parametrize(
    "asked",
    [
        lambda api: api.post(f"{FPOWERGEN}?format=csv&format=json", json=DIESEL_OF_SITE_S),
        lambda api: api.get("/api/tickers?format=csv&format=json"),
    ],
)
def test_a_format_given_twice_is_a_bad_request(
    api: TestClient, asked: Callable[[TestClient], httpx2.Response]
) -> None:
    response = asked(api)

    assert response.status_code == 400
    assert response.json()["errors"] == [
        {
            "detail": "format: 'csv' and 'json' are given, and it takes one value",
            "parameter": "format",
        }
    ]


@pytest.fixture
def without_pyarrow(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hide pyarrow, as if combupy[arrow] weren't installed."""
    monkeypatch.setitem(sys.modules, "pyarrow", None)


@pytest.mark.usefixtures("without_pyarrow")
@pytest.mark.parametrize("format", ["arrow", "parquet"])
@pytest.mark.parametrize("asked_by", ["parameter", "Accept"])
def test_arrow_or_parquet_without_pyarrow_is_not_acceptable_with_the_extra_to_install(
    api: TestClient, format: str, asked_by: str
) -> None:
    detail = f"the {format} format needs pyarrow, which is missing: install combupy[arrow]"
    if asked_by == "parameter":
        asked_for: dict[str, Any] = {"params": {"format": format}}
        item = {"detail": f"format: {detail}", "parameter": "format"}
    else:
        asked_for = {"headers": {"Accept": f"{MEDIA_TYPES[format]}, text/html"}}
        item = {"detail": detail}

    response = api.post(FPOWERGEN, json=DIESEL_OF_SITE_S, **asked_for)

    assert response.status_code == 406
    assert response.json() == {
        "type": "about:blank",
        "title": "Not Acceptable",
        "status": 406,
        "detail": detail,
        "errors": [item],
    }


@pytest.mark.usefixtures("without_pyarrow")
@pytest.mark.parametrize(
    ("accept", "format"),
    [
        ("application/vnd.apache.parquet, text/csv;q=0.5", "csv"),
        ("application/vnd.apache.arrow.stream, */*;q=0.1", "json"),
        ("*/*", "json"),
    ],
)
def test_without_pyarrow_the_accept_header_chooses_among_the_other_formats(
    api: TestClient, accept: str, format: str
) -> None:
    response = api.post(FPOWERGEN, json=DIESEL_OF_SITE_S, headers={"Accept": accept})

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == CONTENT_TYPES[format]
    assert decoded(response) == {
        "json": lambda answer: answer,
        "csv": as_csv,
    }[format](decoded(api.post(FPOWERGEN, json=DIESEL_OF_SITE_S)))


def test_the_built_in_routes_need_no_pyarrow() -> None:
    hidden = "import sys; sys.modules['pyarrow'] = None; "

    imported = subprocess.run(
        [sys.executable, "-c", hidden + "import combupy.web, combupy.web.api"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert (imported.returncode, imported.stderr) == (0, "")


OPENAPI_MEDIA_TYPES = {
    "json": "application/json",
    "csv": "text/csv",
    "arrow": "application/vnd.apache.arrow.stream",
    "parquet": "application/vnd.apache.parquet",
}
"""The media type of each format, as the OpenAPI document names it."""


def test_the_openapi_document_lists_each_format_of_points_with_its_media_type(
    api: TestClient,
) -> None:
    document = api.get("/openapi.json").json()

    answering_points = {
        (method.upper(), path): operation
        for path, item in document["paths"].items()
        for method, operation in item.items()
        if operation["responses"]["200"].get("content", {}).get("application/json")
        == {"schema": {"$ref": "#/components/schemas/Points"}}
    }
    assert set(answering_points) == {
        ("POST", "/api/tickers/{code}/values"),
        ("GET", "/api/series/{id}/points"),
    }
    for operation in answering_points.values():
        ok = operation["responses"]["200"]
        assert list(ok["content"]) == list(OPENAPI_MEDIA_TYPES.values())
        for name in FORMATS:
            assert ok["content"][OPENAPI_MEDIA_TYPES[name]]["schema"]["description"]
        assert ok["content"]["text/csv"]["schema"]["type"] == "string"
        assert list(ok["headers"]) == ["Combupy-Columns"]
        assert ok["headers"]["Combupy-Columns"]["description"]
        assert ok["headers"]["Combupy-Columns"]["schema"] == {"type": "string"}
        [format] = [each for each in operation["parameters"] if each["name"] == "format"]
        assert (format["in"], format["required"], format["schema"]) == (
            "query",
            False,
            {"type": "string", "enum": ["json", "csv", "arrow", "parquet"]},
        )
        for name, media_type in OPENAPI_MEDIA_TYPES.items():
            assert f"`{name}` (`{media_type}`)" in format["description"]
        assert "Accept" in format["description"]


@pytest.mark.parametrize("format", FORMATS)
@pytest.mark.parametrize(
    ("code", "values", "parameters"),
    [
        ("FPOWERGEN", {"power_plant": "cl.site.s", "fuel": "diesel", "scenario": "avg"}, {}),
        ("FSOLARFC", {"power_plant": "cl.site.s"}, {"issue": "all", "tz": "UTC"}),
    ],
    ids=["single axis", "double axis"],
)
def test_one_series_points_come_in_each_format_as_in_json(
    api: TestClient,
    format: str,
    code: str,
    values: dict[str, str],
    parameters: dict[str, str],
) -> None:
    url = f"/api/series/{series_id(code, **values)}/points"
    answer = api.get(url, params=parameters).json()

    asked_by_name = api.get(url, params={**parameters, "format": format})
    asked_by_type = api.get(url, params=parameters, headers={"Accept": MEDIA_TYPES[format]})

    assert answer["records"]
    for response in (asked_by_name, asked_by_type):
        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == MEDIA_TYPES[format]
        assert decoded(response) == EXPECTED[format](answer)


@pytest.mark.usefixtures("generation", "allowed")
def test_a_web_page_on_an_allowed_origin_may_read_the_columns_header(demo: Project) -> None:
    client = TestClient(get_asgi_application())

    response = client.post(
        FPOWERGEN,
        params={"format": "csv"},
        json=SITE_S_BY_FUEL,
        headers={"Origin": DASHBOARD},
    )

    assert response.status_code == 200
    assert cors_headers(response) == {
        "access-control-allow-origin": DASHBOARD,
        "access-control-expose-headers": "Combupy-Columns",
    }
    assert json.loads(response.headers["Combupy-Columns"]) == {
        "coal": {"fuel": "coal"},
        "diesel": {"fuel": "diesel"},
    }


@pytest.mark.parametrize("format", FORMATS)
def test_an_error_is_a_problem_whatever_the_format_asked_for(api: TestClient, format: str) -> None:
    invalid = api.post(
        FPOWERGEN, params={"format": format}, json={"dimensions": {"power_plant": "keep"}}
    )
    unknown = api.get("/api/series/999999/points", headers={"Accept": MEDIA_TYPES[format]})

    assert (invalid.status_code, unknown.status_code) == (422, 404)
    for response in (invalid, unknown):
        assert response.headers["content-type"] == "application/problem+json"
