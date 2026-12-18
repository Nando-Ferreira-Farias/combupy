"""Querying a ticker over HTTP: an API caller sends any query to `POST /api/tickers/{code}/values`,
with the range and `tz` in the query string and the dimension operations, issue mode and resample
in a JSON body, and gets the points `read_points` reads for the same query, as JSON.

The story is M2's: the hourly generation of sites S and T of the test project (`FPOWERGEN`), at
00:00 and 01:00 on January 1 and 2, 2026, and site S's solar forecast (`FSOLARFC`), run at 06:00 on
January 1, 2 and 3. Plain dates are local days in America/Santiago, the demo project's TIME_ZONE.
"""

from __future__ import annotations

import json
import math
from datetime import datetime
from decimal import Decimal
from http import HTTPStatus
from typing import Any

import httpx2
import pytest
from starlette.testclient import TestClient

from combupy.registry import Registry
from combupy.timeseries import (
    EntityDimension,
    Query,
    QueryError,
    QueryResult,
    Ticker,
    create_ticker,
    read_points,
    write_points,
)
from tests.test_double_axis import FORECAST, RUN_1, RUN_2, RUN_3, forecast
from tests.test_points import GENERATION, at, point
from tests.testproject.models import Site

FPOWERGEN = "/api/tickers/FPOWERGEN/values"

STATUS = Ticker(
    "FSTATUS",
    "Plant status",
    value_type="text",
    time_axis_mode="single",
    data_table="plant_status",
    dimensions=[EntityDimension("power_plant", Site)],
)

OUT_OF_RANGE = "is out of range: an instant is between the years 1 and 9999, in UTC"
"""What an instant beyond those a timestamp holds is, after its text."""


@pytest.fixture
def generation(timeseries: str, project_data: Registry) -> None:
    """The generation ticker and the solar forecast ticker, on the test project's data, with
    their points, and the plants' status ticker, which holds text."""
    create_ticker(GENERATION)
    create_ticker(FORECAST)
    create_ticker(STATUS)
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


GIVEN_OUTSIDE_THE_BODY = ("ticker", "from", "until", "until_inclusive", "time_zone")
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
    assert operation["responses"]["200"]["content"]["application/json"] == {
        "schema": {"$ref": "#/components/schemas/Points"}
    }
    schemas = document["components"]["schemas"]
    query = Query.model_json_schema(ref_template="#/components/schemas/{model}")
    body = schemas["QueryBody"]
    assert body["properties"] == {
        name: field
        for name, field in query["properties"].items()
        if name not in GIVEN_OUTSIDE_THE_BODY
    }
    assert set(body["properties"]) == {"dimensions", "issue", "resample"}
    assert body["additionalProperties"] is False
    for name, definition in query["$defs"].items():
        assert schemas[name] == definition, name
    parameters = {
        parameter["name"]: (parameter["in"], parameter["required"], parameter["schema"])
        for parameter in operation["parameters"]
    }
    assert parameters == {
        "code": ("path", True, {"type": "string"}),
        "tz": ("query", False, {"type": "string"}),
        "from": ("query", False, {"type": "string"}),
        "until": ("query", False, {"type": "string"}),
        "until_inclusive": ("query", False, {"type": "boolean", "default": False}),
        "format": ("query", False, {"type": "string", "enum": ["json", "csv", "arrow", "parquet"]}),
    }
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


def problem(response: Any, status: int) -> dict[str, Any]:
    """The problem that `response` answers, with the HTTP status `status`."""
    assert response.status_code == status, response.text
    assert response.headers["content-type"] == "application/problem+json"
    body: dict[str, Any] = response.json()
    assert body["status"] == status
    return body


def test_an_unknown_ticker_is_not_found(api: TestClient) -> None:
    response = api.post("/api/tickers/FNOTHING/values", json={"dimensions": {}})

    assert problem(response, 404) == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
        "detail": "there is no ticker FNOTHING",
        "errors": [{"detail": "there is no ticker FNOTHING"}],
    }


@pytest.mark.parametrize("body", [b'{"dimensions": {', b"", b"dimensions"])
def test_a_body_that_isn_t_json_is_a_bad_request(api: TestClient, body: bytes) -> None:
    response = api.post(FPOWERGEN, content=body)

    found = problem(response, 400)
    assert found["detail"] == "the body isn't JSON"
    [item] = found["errors"]
    assert item["detail"].startswith("the body isn't JSON: ")


def test_every_malformed_query_parameter_is_listed_in_a_bad_request(api: TestClient) -> None:
    response = api.post(
        FPOWERGEN,
        params={
            "from": "soon",
            "until": "2026-01-01T03:00 00:00",
            "until_inclusive": "yes",
            "tz": "Mars",
        },
        json=DIESEL_OF_SITE_S,
    )

    found = problem(response, 400)
    assert found["detail"] == "the parameters tz, from, until and until_inclusive are malformed"
    assert found["errors"] == [
        {"detail": "tz: 'Mars' is not a known time zone", "parameter": "tz"},
        {"detail": "from: 'soon' is not a date or an ISO timestamp", "parameter": "from"},
        {
            "detail": "until: '2026-01-01T03:00 00:00' is not a date or an ISO timestamp (a + in a"
            " query string reads as a space: write it as %2B)",
            "parameter": "until",
        },
        {"detail": "until_inclusive: 'yes' is not true or false", "parameter": "until_inclusive"},
    ]


def test_an_instant_beyond_the_years_a_timestamp_holds_is_refused_where_it_is(
    api: TestClient,
) -> None:
    beyond = "0001-01-01T00:00:00+14:00"
    under = {"entity": "cl.region.nuble", "hierarchy": "geo_admin", "as_of": beyond}
    body = {"dimensions": {"power_plant": {"keep": {}, "under": under}, "fuel": "diesel"}}
    body["dimensions"]["scenario"] = "avg"

    in_the_query_string = api.post(FPOWERGEN, params={"from": beyond}, json=DIESEL_OF_SITE_S)
    in_the_time_zone = api.post(
        FPOWERGEN, params={"until": "0001-01-01", "tz": "Asia/Tokyo"}, json=DIESEL_OF_SITE_S
    )
    in_the_body = api.post(FPOWERGEN, json=body)

    assert problem(in_the_query_string, 400)["errors"] == [
        {
            "detail": f"from: '{beyond}' {OUT_OF_RANGE}",
            "parameter": "from",
        }
    ]
    assert problem(in_the_time_zone, 400)["errors"] == [
        {
            "detail": f"until: '0001-01-01' {OUT_OF_RANGE}",
            "parameter": "until",
        }
    ]
    assert problem(in_the_body, 422)["errors"] == [
        {
            "detail": f"dimensions.power_plant.under.as_of: '{beyond}' {OUT_OF_RANGE}",
            "pointer": "/dimensions/power_plant/under/as_of",
        }
    ]


def test_a_body_stating_the_ticker_the_range_or_the_time_zone_is_refused_naming_each(
    api: TestClient,
) -> None:
    body = {
        "ticker": "FPOWERGEN",
        "from": "2026-01-01",
        "until": "2026-01-02",
        "until_inclusive": True,
        "time_zone": "UTC",
        **DIESEL_OF_SITE_S,
    }

    response = api.post(FPOWERGEN, json=body)

    assert problem(response, 422) == {
        "type": "about:blank",
        "title": HTTPStatus(422).phrase,  # Its phrase changed in Python 3.13.
        "status": 422,
        "detail": "the query of FPOWERGEN is refused",
        "errors": [
            {
                "detail": "ticker: the path gives the ticker, so the body can't state it",
                "pointer": "/ticker",
            },
            {
                "detail": "from: the query string gives the range, so the body can't state it",
                "pointer": "/from",
            },
            {
                "detail": "until: the query string gives the range, so the body can't state it",
                "pointer": "/until",
            },
            {
                "detail": "until_inclusive: the query string gives the range, so the body can't"
                " state it",
                "pointer": "/until_inclusive",
            },
            {
                "detail": "time_zone: the query string gives the time zone, as tz, so the body"
                " can't state it",
                "pointer": "/time_zone",
            },
        ],
    }


def test_a_query_unfit_for_its_ticker_is_refused_with_every_problem_at_once(
    api: TestClient,
) -> None:
    dimensions = {
        "power_plant": {"keep": {}, "under": {"entity": "cl.region.nuble", "hierarchy": "roads"}},
        "colour": "red",
    }

    response = api.post(
        FPOWERGEN, json={"from_": "2026-01-01", "dimensions": dimensions, "issue": "all"}
    )

    found = problem(response, 422)
    assert found["detail"] == "the query of FPOWERGEN is refused"
    problems = [
        "every dimension needs an operation, and the dimensions fuel and scenario have none",
        "FPOWERGEN has no dimension colour",
        "the dimension power_plant can't select the entities in the hierarchy roads, since there"
        " is no such hierarchy",
        "FPOWERGEN is a single-axis ticker, so a query of it takes no issue mode",
    ]
    assert found["errors"] == [
        {
            "detail": "from_: the query string gives the range, as from, so the body can't"
            " state it",
            "pointer": "/from_",
        },
        *({"detail": text} for text in problems),
    ]
    with pytest.raises(QueryError) as error:  # As M2 refuses it.
        read_points(Query(ticker="FPOWERGEN", dimensions=dimensions, issue="all"))
    assert error.value.problems == problems


def test_reducing_or_resampling_a_ticker_that_holds_text_is_refused(api: TestClient) -> None:
    body = {
        "dimensions": {"power_plant": {"reduce": "count"}},
        "resample": {"every": "1 day", "agg": "count"},
    }

    response = api.post("/api/tickers/FSTATUS/values", json=body)

    assert problem(response, 422)["errors"] == [
        {
            "detail": "the dimension power_plant can't be reduced, since FSTATUS holds text"
            " values, not numbers"
        },
        {"detail": "FSTATUS can't be resampled, since it holds text values, not numbers"},
    ]


def test_an_under_selector_naming_an_unknown_entity_is_refused(api: TestClient) -> None:
    under = {"entity": "cl.region.atlantis", "hierarchy": "geo_admin"}
    body = {
        "dimensions": {
            "power_plant": {"reduce": "sum", "under": under},
            "fuel": "diesel",
            "scenario": "avg",
        }
    }

    response = api.post(FPOWERGEN, json=body)

    assert problem(response, 422)["errors"] == [
        {
            "detail": "the dimension power_plant can't select the entities under"
            " cl.region.atlantis, since there is no such entity"
        }
    ]


def test_a_body_the_query_model_can_t_read_is_refused_with_each_problem_where_it_is(
    api: TestClient,
) -> None:
    body = {
        "dimensions": {
            "power_plant": {"reduce": "median"},
            "fuel": True,
            "scenario": {"keep": {"include": []}},
        },
        "issue": {"known_at": "soon"},
        "colour": "red",
    }

    response = api.post(FPOWERGEN, json=body)

    found = problem(response, 422)
    assert found["detail"] == "the query of FPOWERGEN is refused"
    assert found["errors"] == [
        {
            "detail": "dimensions.power_plant.reduce: Input should be 'sum', 'mean', 'min', 'max'"
            " or 'count'",
            "pointer": "/dimensions/power_plant/reduce",
        },
        {
            "detail": "dimensions.fuel: an operation is a value or a list of values to filter by,"
            " one of the words keep or pivot, or an object that names one of filter, keep, reduce"
            " or pivot",
            "pointer": "/dimensions/fuel",
        },
        {
            "detail": "dimensions.scenario.keep.include: an include needs at least one value",
            "pointer": "/dimensions/scenario/keep/include",
        },
        {
            "detail": "issue.known_at: 'soon' is not a date or an ISO timestamp",
            "pointer": "/issue/known_at",
        },
        {"detail": "colour: Extra inputs are not permitted", "pointer": "/colour"},
    ]


def test_an_entity_id_beyond_a_bigint_is_refused_where_it_is(api: TestClient) -> None:
    body = {"dimensions": {"power_plant": 2**70, "fuel": "diesel", "scenario": "avg"}}

    response = api.post(FPOWERGEN, json=body)

    assert problem(response, 422)["errors"] == [
        {
            "detail": "dimensions.power_plant: an entity's id is a 64-bit integer, and"
            " 1180591620717411303424 is beyond its range",
            "pointer": "/dimensions/power_plant",
        }
    ]


def test_a_body_the_query_model_can_t_read_still_lists_its_dimensions_problems(
    api: TestClient,
) -> None:
    body = {"dimensions": {"power_plant": {"reduce": "median"}, "colour": "red"}}

    response = api.post(FPOWERGEN, json=body)

    assert problem(response, 422)["errors"] == [
        {
            "detail": "dimensions.power_plant.reduce: Input should be 'sum', 'mean', 'min', 'max'"
            " or 'count'",
            "pointer": "/dimensions/power_plant/reduce",
        },
        {
            "detail": "every dimension needs an operation, and the dimensions fuel and scenario"
            " have none"
        },
        {"detail": "FPOWERGEN has no dimension colour"},
    ]


def test_a_missing_field_is_pointed_at_where_it_belongs(api: TestClient) -> None:
    under = {"entity": "cl.region.nuble"}
    body = {
        "dimensions": {
            "power_plant": {"keep": {}, "under": under},
            "fuel": "diesel",
            "scenario": "avg",
        }
    }

    response = api.post(FPOWERGEN, json=body)

    assert problem(response, 422)["errors"] == [
        {
            "detail": "dimensions.power_plant.under.hierarchy: Field required",
            "pointer": "/dimensions/power_plant/under/hierarchy",
        }
    ]


@pytest.mark.parametrize("body", [b"[]", b'"keep"', b"1", b"null"])
def test_a_body_that_isn_t_an_object_is_refused(api: TestClient, body: bytes) -> None:
    response = api.post(FPOWERGEN, content=body)

    assert problem(response, 422)["errors"] == [
        {
            "detail": "the body is a JSON object of the query's dimensions, issue and resample",
            "pointer": "",
        }
    ]


def test_with_time_series_off_the_values_route_is_not_mounted(client: TestClient) -> None:
    response = client.post(FPOWERGEN, json=DIESEL_OF_SITE_S)

    assert problem(response, 404)["detail"] == f"no route matches {FPOWERGEN}"
    document = client.get("/openapi.json").json()
    assert not [path for path in document["paths"] if path.startswith("/api/tickers")]
    assert "QueryBody" not in document["components"]["schemas"]


PARITY: list[tuple[str, dict[str, str], bytes]] = [
    (FPOWERGEN, {"from": "2026-01-01", "tz": "UTC"}, json.dumps(DIESEL_OF_SITE_S).encode()),
    (FPOWERGEN, {}, json.dumps(SCENARIOS["pivot"][1]).encode()),
    *(
        (FPOWERGEN, {"format": format}, json.dumps(SCENARIOS["pivot"][1]).encode())
        for format in ("csv", "arrow", "parquet", "xml")
    ),
    ("/api/tickers/FSOLARFC/values", {}, json.dumps(SCENARIOS["every issue"][1]).encode()),
    (FPOWERGEN, {"until_inclusive": "maybe"}, json.dumps(DIESEL_OF_SITE_S).encode()),
    (FPOWERGEN, {}, b'{"ticker": "FPOWERGEN", "dimensions": {"fuel": true}}'),
    (FPOWERGEN, {}, b"{"),
    ("/api/tickers/FNOTHING/values", {}, b"{}"),
]
"""Queries to send to the ASGI and the WSGI applications, as (path, query string, body)."""


@pytest.mark.parametrize(("path", "parameters", "body"), PARITY)
def test_the_wsgi_application_answers_the_values_route_as_the_asgi_application(
    api: TestClient,
    wsgi_client: httpx2.Client,
    path: str,
    parameters: dict[str, str],
    body: bytes,
) -> None:
    asgi = api.post(path, params=parameters, content=body)

    wsgi = wsgi_client.post(path, params=parameters, content=body)

    assert wsgi.status_code == asgi.status_code
    assert wsgi.headers["content-type"] == asgi.headers["content-type"]
    assert wsgi.content == asgi.content
