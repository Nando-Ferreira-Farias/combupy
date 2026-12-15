"""Querying a ticker over HTTP: an API caller sends any query to `POST /api/tickers/{code}/values`,
with the range and `tz` in the query string and the dimension operations, issue mode and resample
in a JSON body, and gets the points `read_points` reads for the same query, as JSON.

The story is M2's: the hourly generation of sites S and T of the test project (`FPOWERGEN`), at
00:00 and 01:00 on January 1 and 2, 2026, and site S's solar forecast (`FSOLARFC`), run at 06:00 on
January 1, 2 and 3. Plain dates are local days in America/Santiago, the demo project's TIME_ZONE.
"""

from __future__ import annotations

import math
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


SCENARIOS: dict[str, tuple[str, dict[str, Any]]] = {
    "filter": (
        "FPOWERGEN",
        {
            "dimensions": {
                "power_plant": ["cl.site.s", "cl.site.t"],
                "fuel": "diesel",
                "scenario": "avg",
            }
        },
    ),
    "keep": (
        "FPOWERGEN",
        {
            "dimensions": {
                "power_plant": "keep",
                "fuel": {"keep": {"exclude": "coal"}},
                "scenario": "keep",
            }
        },
    ),
    "reduce": (
        "FPOWERGEN",
        {
            "dimensions": {
                "power_plant": {"reduce": "sum"},
                "fuel": "keep",
                "scenario": {"reduce": "max"},
            }
        },
    ),
    "reduce to a count": (
        "FPOWERGEN",
        {"dimensions": {"power_plant": {"reduce": "count"}, "fuel": "diesel", "scenario": "avg"}},
    ),
    "pivot": (
        "FPOWERGEN",
        {
            "dimensions": {
                "power_plant": "keep",
                "fuel": "pivot",
                "scenario": {"pivot": {"include": "avg"}},
            }
        },
    ),
    "under": (
        "FPOWERGEN",
        {
            "dimensions": {
                "power_plant": {
                    "reduce": "sum",
                    "under": {
                        "entity": "cl.region.nuble",
                        "hierarchy": "geo_admin",
                        "as_of": "2019-01-01",
                    },
                },
                "fuel": "diesel",
                "scenario": "avg",
            }
        },
    ),
    "resample": (
        "FPOWERGEN",
        {
            "dimensions": {"power_plant": "keep", "fuel": "keep", "scenario": "avg"},
            "resample": {"every": "1 day", "agg": "sum"},
        },
    ),
    "known at an instant": (
        "FSOLARFC",
        {"dimensions": {"power_plant": "cl.site.s"}, "issue": {"known_at": "2026-01-02T12:00"}},
    ),
    "known at now": ("FSOLARFC", {"dimensions": {"power_plant": "cl.site.s"}, "issue": "known_at"}),
    "no issue mode": ("FSOLARFC", {"dimensions": {"power_plant": "cl.site.s"}}),
    "at one issue": (
        "FSOLARFC",
        {"dimensions": {"power_plant": "cl.site.s"}, "issue": {"at": "2026-01-02T06:00"}},
    ),
    "every issue": ("FSOLARFC", {"dimensions": {"power_plant": "keep"}, "issue": "all"}),
}
"""M2's query scenarios, as the values route's ticker and body: each operation, under, resample,
and each issue mode on a double-axis ticker."""


@pytest.mark.parametrize(("code", "body"), SCENARIOS.values(), ids=SCENARIOS.keys())
def test_each_query_answers_the_points_read_points_reads(
    api: TestClient, code: str, body: dict[str, Any]
) -> None:
    answer = values(api, code, body)

    assert answer["records"]
    assert answer == python(code, body)


def test_a_pivoted_result_carries_the_columns_map_back_to_dimension_values(
    api: TestClient,
) -> None:
    body = {"dimensions": {"power_plant": "cl.site.s", "fuel": "pivot", "scenario": "pivot"}}

    answer = values(api, "FPOWERGEN", body)

    assert answer["names"] == ["power_plant", "ref_ts", "coal|avg", "diesel|avg", "diesel|p90"]
    assert answer["columns"] == {
        "coal|avg": {"fuel": "coal", "scenario": "avg"},
        "diesel|avg": {"fuel": "diesel", "scenario": "avg"},
        "diesel|p90": {"fuel": "diesel", "scenario": "p90"},
    }
    assert answer["records"] == [
        ["cl.site.s", "2026-01-01T00:00:00-03:00", 100.0, 1.0, 5.0],
        ["cl.site.s", "2026-01-01T01:00:00-03:00", 200.0, 2.0, 6.0],
        ["cl.site.s", "2026-01-02T00:00:00-03:00", 300.0, 3.0, 7.0],
        ["cl.site.s", "2026-01-02T01:00:00-03:00", 400.0, 4.0, 8.0],
    ]
    assert answer == python("FPOWERGEN", body)


DIESEL_OF_SITE_S = {"dimensions": {"power_plant": "cl.site.s", "fuel": "diesel", "scenario": "avg"}}


def ref_ts(answer: dict[str, Any]) -> list[str]:
    """The `ref_ts` of each record of a long answer."""
    position = answer["names"].index("ref_ts")
    return [record[position] for record in answer["records"]]


def test_from_is_included_and_until_excluded(api: TestClient) -> None:
    answer = values(
        api, "FPOWERGEN", DIESEL_OF_SITE_S, **{"from": "2026-01-01T01:00"}, until="2026-01-02T01:00"
    )

    assert ref_ts(answer) == ["2026-01-01T01:00:00-03:00", "2026-01-02T00:00:00-03:00"]


def test_until_inclusive_reads_until_itself(api: TestClient) -> None:
    answer = values(api, "FPOWERGEN", DIESEL_OF_SITE_S, until="2026-01-02", until_inclusive="true")

    assert ref_ts(answer) == [
        "2026-01-01T00:00:00-03:00",
        "2026-01-01T01:00:00-03:00",
        "2026-01-02T00:00:00-03:00",
    ]


def test_tz_gives_the_zone_plain_dates_are_read_in_and_the_offset_of_the_answer(
    api: TestClient,
) -> None:
    # January 1 starts at 11:00 UTC in Pago Pago, after site S's first two points.
    answer = values(
        api, "FPOWERGEN", DIESEL_OF_SITE_S, **{"from": "2026-01-01"}, tz="Pacific/Pago_Pago"
    )

    assert answer["time_zone"] == "Pacific/Pago_Pago"
    assert ref_ts(answer) == ["2026-01-01T16:00:00-11:00", "2026-01-01T17:00:00-11:00"]


@pytest.mark.parametrize(
    "parameters",
    [
        {"from": "2026-01-01", "until": "2026-01-02"},
        {"from": "2026-01-01T01:00", "until": "2026-01-02T00:00", "until_inclusive": "true"},
        {"until": "2026-01-02", "until_inclusive": "false"},
        {"from": "2026-01-02"},
        {"from": "2026-01-01", "until": "2026-01-02", "tz": "UTC"},
        {"from": "2026-01-01T03:00Z", "until": "2026-01-02T03:00:00+00:00", "tz": "Asia/Tokyo"},
    ],
)
def test_the_range_and_tz_read_as_in_python(api: TestClient, parameters: dict[str, str]) -> None:
    answer = values(api, "FPOWERGEN", DIESEL_OF_SITE_S, **parameters)

    assert answer == python(
        "FPOWERGEN",
        DIESEL_OF_SITE_S,
        **{"from": parameters.get("from"), "until": parameters.get("until")},
        until_inclusive=parameters.get("until_inclusive") == "true",
        time_zone=parameters.get("tz"),
    )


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
