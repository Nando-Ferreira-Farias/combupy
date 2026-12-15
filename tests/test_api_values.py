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
