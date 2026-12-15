"""Querying a ticker over HTTP: an API caller sends any query to `POST /api/tickers/{code}/values`,
with the range and `tz` in the query string and the dimension operations, issue mode and resample
in a JSON body, and gets the points `read_points` reads for the same query, as JSON.

The story is M2's: the hourly generation of sites S and T of the test project (`FPOWERGEN`), at
00:00 and 01:00 on January 1 and 2, 2026, and site S's solar forecast (`FSOLARFC`), run at 06:00 on
January 1, 2 and 3. Plain dates are local days in America/Santiago, the demo project's TIME_ZONE.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from datetime import datetime
from decimal import Decimal
from typing import Any

import pytest
from starlette.testclient import TestClient

from combupy.registry import Registry
from combupy.timeseries import Query, QueryResult, create_ticker, read_points, write_points
from tests.test_double_axis import FORECAST, RUN_1, RUN_2, RUN_3, forecast
from tests.test_points import GENERATION, at, point

FPOWERGEN = "/api/tickers/FPOWERGEN/values"


@pytest.fixture
def generation(timeseries: str, project_data: Registry) -> None:
    """The generation ticker and the solar forecast ticker, on the test project's data, with
    their points."""
    create_ticker(GENERATION)
    create_ticker(FORECAST)
    write_points(
        "FPOWERGEN",
        [
            point(plant, fuel, at(day, hour), value, scenario)
            for plant, fuel, scenario, values in [
                ("cl.site.s", "diesel", "avg", (1.0, 2.0, 3.0, 4.0)),
                ("cl.site.s", "coal", "avg", (100.0, 200.0, 300.0, 400.0)),
                ("cl.site.s", "diesel", "p90", (5.0, 6.0, 7.0, 8.0)),
                ("cl.site.t", "diesel", "avg", (10.0, None, 30.0, 40.0)),
            ]
            for (day, hour), value in zip([(1, 0), (1, 1), (2, 0), (2, 1)], values, strict=True)
        ],
    )
    write_points(
        "FSOLARFC",
        [
            forecast(at(2, 0), RUN_1, 100.0),
            forecast(at(2, 12), RUN_1, 110.0),
            forecast(at(3, 0), RUN_1, 120.0),
            forecast(at(2, 12), RUN_2, 111.0),
            forecast(at(3, 0), RUN_2, 121.0),
            forecast(at(3, 12), RUN_3, 132.0),
        ],
    )


@pytest.fixture
def api(generation: None, client: TestClient) -> TestClient:
    """A client of the demo project's application, built with time series on, once the points
    are written."""
    return client


def cell(value: object) -> object:
    """A value of a result read through the Python API, as JSON writes it."""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, float) and math.isnan(value):
        return "NaN"
    return value


def as_json(result: QueryResult) -> dict[str, Any]:
    """A result read through the Python API, as the values route answers it."""
    return {
        "ticker": result.ticker.code,
        "time_zone": result.time_zone,
        "value_type": result.value_type,
        "names": list(result.names),
        "columns": {name: dict(values) for name, values in result.columns.items()},
        "records": [[cell(value) for value in record] for record in result.records],
    }


def values(
    client: TestClient, code: str, body: dict[str, Any], **parameters: str
) -> dict[str, Any]:
    """The answer of the values route to the query `body` of the ticker `code`, with the query
    string `parameters`."""
    response = client.post(f"/api/tickers/{code}/values", params=parameters, json=body)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/json"
    answer: dict[str, Any] = response.json()
    return answer


def python(code: str, body: dict[str, Any], **fields: object) -> dict[str, Any]:
    """The answer `read_points` gives to the query `body` of the ticker `code`, with the query's
    `fields`, as the values route answers it."""
    return as_json(read_points(Query.model_validate({"ticker": code, **fields, **body})))


def test_a_filter_query_answers_the_points_read_points_reads(api: TestClient) -> None:
    body = {"dimensions": {"power_plant": "cl.site.s", "fuel": "diesel", "scenario": "avg"}}

    answer = values(api, "FPOWERGEN", body)

    assert answer == {
        "ticker": "FPOWERGEN",
        "time_zone": "America/Santiago",
        "value_type": "float",
        "names": ["power_plant", "fuel", "scenario", "ref_ts", "value"],
        "columns": {},
        "records": [
            ["cl.site.s", "diesel", "avg", "2026-01-01T00:00:00-03:00", 1.0],
            ["cl.site.s", "diesel", "avg", "2026-01-01T01:00:00-03:00", 2.0],
            ["cl.site.s", "diesel", "avg", "2026-01-02T00:00:00-03:00", 3.0],
            ["cl.site.s", "diesel", "avg", "2026-01-02T01:00:00-03:00", 4.0],
        ],
    }
    assert answer == python("FPOWERGEN", body)


MOVED = ("ticker", "from", "until", "until_inclusive", "time_zone")
"""The query model's fields that the path and the query string give."""


def test_the_openapi_document_describes_the_body_with_the_query_model_s_schema(
    api: TestClient,
) -> None:
    document = api.get("/openapi.json").json()

    operation = document["paths"]["/api/tickers/{code}/values"]["post"]
    assert operation["requestBody"] == {
        "required": True,
        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/QueryBody"}}},
    }
    assert operation["responses"]["200"]["content"] == {
        "application/json": {"schema": {"$ref": "#/components/schemas/Points"}}
    }
    schemas = document["components"]["schemas"]
    query = Query.model_json_schema(ref_template="#/components/schemas/{model}")
    body = schemas["QueryBody"]
    assert body["properties"] == {
        name: field for name, field in query["properties"].items() if name not in MOVED
    }
    assert set(body["properties"]) == {"dimensions", "issue", "resample"}
    assert body["additionalProperties"] is False
    for name, definition in query["$defs"].items():
        assert schemas[name] == definition, name
    assert set(schemas["Points"]["properties"]) == {
        "ticker",
        "time_zone",
        "value_type",
        "names",
        "columns",
        "records",
    }


def test_the_openapi_document_describes_the_short_forms_of_the_body(api: TestClient) -> None:
    schemas = api.get("/openapi.json").json()["components"]["schemas"]

    written = schemas["WrittenOperation"]
    assert written["anyOf"] == [
        {"$ref": "#/components/schemas/DimensionValue"},
        {"$ref": "#/components/schemas/DimensionValueList"},
        {"enum": ["keep", "pivot"], "type": "string"},
        {"$ref": "#/components/schemas/Operation"},
    ]
    for short_form in ("a value or a list of values", "`keep`", "`pivot`"):
        assert short_form in written["description"], short_form
    assert {"const": "known_at", "type": "string"} in schemas["IssueMode"]["oneOf"]
    assert '`"known_at"`' in schemas["IssueMode"]["description"]
