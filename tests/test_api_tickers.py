"""Tickers and series over HTTP: an API caller lists the tickers and reads one ticker's definition,
lists a ticker's series filtered by dimension values, and reads one series' points by its id,
each as the Python API reads them.

The story is the one of the values route (`test_api_values`): the hourly generation of sites S and
T of the test project (`FPOWERGEN`), at 00:00 and 01:00 on January 1 and 2, 2026, site S's solar
forecast (`FSOLARFC`), run at 06:00 on January 1, 2 and 3, and the plants' status (`FSTATUS`),
which holds text. Plain dates are local days in America/Santiago, the demo project's TIME_ZONE.
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Any

import httpx2
import pytest
from starlette.testclient import TestClient

from combupy.query import entities
from combupy.timeseries import Series, Ticker, query_series, series_of, tickers
from tests.support import Project
from tests.test_api_streaming import capped
from tests.test_api_values import api, generation
from tests.test_api_values import as_json as points_as_json

__all__ = ["api", "generation"]  # The fixtures, imported for pytest to find here.


def body(client: TestClient, url: str, **parameters: str) -> dict[str, Any]:
    """The JSON body of a successful answer to a GET of `url`, with the query string
    `parameters`."""
    # Empty parameters would take the place of the query string in `url`.
    response = client.get(url, params=parameters or None)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/json"
    answer: dict[str, Any] = response.json()
    return answer


def walked(client: TestClient, url: str) -> list[list[dict[str, Any]]]:
    """The results of each page of the list at `url`, walking `next` to the end."""
    pages: list[list[dict[str, Any]]] = []
    next: str | None = url
    while next is not None:
        page = body(client, next)
        pages.append(page["results"])
        next = page["next"]
    return pages


def definition(ticker: Ticker) -> dict[str, Any]:
    """A ticker's definition read through the Python API, as the HTTP API answers it."""
    return {
        "code": ticker.code,
        "name": ticker.name,
        "value_type": ticker.value_type,
        "time_axis_mode": ticker.time_axis_mode,
        "data_table": ticker.data_table,
        "dimensions": [
            {
                "name": dimension.name,
                "kind": dimension.kind,
                "entity_type": getattr(dimension, "entity_type", None),
            }
            for dimension in ticker.dimensions
        ],
        "description": ticker.description,
        "unit": ticker.unit,
    }


GENERATION_DEFINITION = {
    "code": "FPOWERGEN",
    "name": "Power generation",
    "value_type": "float",
    "time_axis_mode": "single",
    "data_table": "generation",
    "dimensions": [
        {"name": "power_plant", "kind": "entity", "entity_type": "site"},
        {"name": "fuel", "kind": "value", "entity_type": None},
        {"name": "scenario", "kind": "value", "entity_type": None},
    ],
    "description": "",
    "unit": "MWh",
}


def test_the_tickers_are_listed_by_code_with_their_definitions(api: TestClient) -> None:
    listed = body(api, "/api/tickers")

    assert [ticker["code"] for ticker in listed["results"]] == ["FPOWERGEN", "FSOLARFC", "FSTATUS"]
    assert listed["results"][0] == GENERATION_DEFINITION
    assert listed == {"results": [definition(ticker) for ticker in tickers()], "next": None}


@pytest.mark.parametrize(("limit", "sizes"), [("1", [1, 1, 1]), ("2", [2, 1]), ("3", [3])])
def test_walking_next_gives_every_ticker_once_in_order(
    api: TestClient, limit: str, sizes: list[int]
) -> None:
    pages = walked(api, f"/api/tickers?limit={limit}")

    assert [len(page) for page in pages] == sizes
    assert [ticker for page in pages for ticker in page] == [
        definition(ticker) for ticker in tickers()
    ]


def test_one_ticker_s_definition_is_read_by_its_code(api: TestClient) -> None:
    forecast = body(api, "/api/tickers/FSOLARFC")

    assert body(api, "/api/tickers/FPOWERGEN") == GENERATION_DEFINITION
    assert forecast["time_axis_mode"] == "double"
    assert forecast == definition(tickers()[1])


def problem(response: Any, status: int) -> dict[str, Any]:
    """The problem that `response` answers, with the HTTP status `status`."""
    assert response.status_code == status, response.text
    assert response.headers["content-type"] == "application/problem+json"
    answer: dict[str, Any] = response.json()
    assert answer["status"] == status
    return answer


def test_an_unknown_ticker_is_not_found(api: TestClient) -> None:
    response = api.get("/api/tickers/FNOTHING")

    assert problem(response, 404) == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
        "detail": "there is no ticker FNOTHING",
        "errors": [{"detail": "there is no ticker FNOTHING"}],
    }


@pytest.mark.parametrize(
    ("parameters", "name", "text"),
    [
        ({"cursor": "abc"}, "cursor", "'abc' is not a cursor: use the next URL of the page before"),
        # The cursor of an entity list: a numeric id, not a ticker's code.
        (
            {"cursor": "WzVd"},
            "cursor",
            "'WzVd' is not a cursor: use the next URL of the page before",
        ),
        ({"limit": "1001"}, "limit", "1001 is not a whole number from 1 to 1000"),
    ],
)
def test_a_malformed_parameter_of_the_tickers_list_is_a_bad_request_naming_it(
    api: TestClient, parameters: dict[str, str], name: str, text: str
) -> None:
    response = api.get("/api/tickers", params=parameters)

    assert problem(response, 400) == {
        "type": "about:blank",
        "title": "Bad Request",
        "status": 400,
        "detail": f"the parameter {name} is malformed",
        "errors": [{"detail": f"{name}: {text}", "parameter": name}],
    }


def site(key: str) -> int:
    """The numeric id of the site `key`."""
    return entities("site").get(key=key).id


def as_json(series: Series) -> dict[str, Any]:
    """A series read through the Python API, as the HTTP API answers it."""
    return {"id": series.id, "ticker": series.ticker, "dimensions": dict(series.dimensions)}


FPOWERGEN_SERIES = "/api/tickers/FPOWERGEN/series"


def test_a_ticker_s_series_are_listed_in_id_order_with_entities_by_id(api: TestClient) -> None:
    listed = body(api, FPOWERGEN_SERIES)

    s, t = site("cl.site.s"), site("cl.site.t")
    assert sorted(tuple(series["dimensions"].values()) for series in listed["results"]) == sorted(
        [(s, "diesel", "avg"), (s, "coal", "avg"), (s, "diesel", "p90"), (t, "diesel", "avg")]
    )
    assert [list(series["dimensions"]) for series in listed["results"]] == [
        ["power_plant", "fuel", "scenario"]
    ] * 4
    ids = [series["id"] for series in listed["results"]]
    assert ids == sorted(ids)
    assert listed == {
        "results": [as_json(series) for series in series_of("FPOWERGEN")],
        "next": None,
    }


def test_a_ticker_s_series_are_filtered_by_dimension_values_entities_by_id(
    api: TestClient,
) -> None:
    s = site("cl.site.s")

    diesel_avg = body(api, FPOWERGEN_SERIES, fuel="diesel", scenario="avg")
    of_site_s = body(api, FPOWERGEN_SERIES, power_plant=str(s))
    coal_of_site_s = body(api, FPOWERGEN_SERIES, power_plant=str(s), fuel="coal")

    assert [series["dimensions"]["power_plant"] for series in diesel_avg["results"]] == [
        series.dimensions["power_plant"]
        for series in series_of("FPOWERGEN", {"fuel": "diesel", "scenario": "avg"})
    ]
    assert diesel_avg["results"] == [
        as_json(series) for series in series_of("FPOWERGEN", {"fuel": "diesel", "scenario": "avg"})
    ]
    assert len(diesel_avg["results"]) == 2
    assert of_site_s["results"] == [
        as_json(series) for series in series_of("FPOWERGEN", {"power_plant": s})
    ]
    assert len(of_site_s["results"]) == 3
    assert [series["dimensions"] for series in coal_of_site_s["results"]] == [
        {"power_plant": s, "fuel": "coal", "scenario": "avg"}
    ]
    assert body(api, FPOWERGEN_SERIES, fuel="wind") == {"results": [], "next": None}
    assert body(api, FPOWERGEN_SERIES, power_plant="999999") == {"results": [], "next": None}
    assert body(api, FPOWERGEN_SERIES, power_plant="9" * 30) == {"results": [], "next": None}


@pytest.mark.parametrize(("limit", "sizes"), [("1", [1, 1, 1, 1]), ("3", [3, 1])])
def test_walking_next_gives_every_series_once_in_order(
    api: TestClient, limit: str, sizes: list[int]
) -> None:
    pages = walked(api, f"{FPOWERGEN_SERIES}?limit={limit}")

    assert [len(page) for page in pages] == sizes
    assert [series for page in pages for series in page] == [
        as_json(series) for series in series_of("FPOWERGEN")
    ]


def test_walking_next_of_filtered_series_keeps_the_filter(api: TestClient) -> None:
    pages = walked(api, f"{FPOWERGEN_SERIES}?fuel=diesel&limit=2")

    assert [len(page) for page in pages] == [2, 1]
    assert [series for page in pages for series in page] == [
        as_json(series) for series in series_of("FPOWERGEN", {"fuel": "diesel"})
    ]


def test_the_series_of_an_unknown_ticker_are_not_found(api: TestClient) -> None:
    response = api.get("/api/tickers/FNOTHING/series")

    assert problem(response, 404)["errors"] == [{"detail": "there is no ticker FNOTHING"}]


def test_filters_on_unknown_dimensions_or_with_values_a_dimension_can_t_hold_are_bad_requests(
    api: TestClient,
) -> None:
    response = api.get(
        FPOWERGEN_SERIES,
        params={"colour": "red", "power_plant": "cl.site.s", "fuel": "", "scenario": "avg"},
    )

    assert problem(response, 400) == {
        "type": "about:blank",
        "title": "Bad Request",
        "status": 400,
        "detail": "the parameters colour, power_plant and fuel are malformed",
        "errors": [
            {"detail": "colour: FPOWERGEN has no dimension colour", "parameter": "colour"},
            {
                "detail": "power_plant: 'cl.site.s' is not an entity id, which is a whole number",
                "parameter": "power_plant",
            },
            {"detail": "fuel: a value is required", "parameter": "fuel"},
        ],
    }


def test_a_dimension_filtered_twice_is_a_bad_request_naming_it(api: TestClient) -> None:
    response = api.get(f"{FPOWERGEN_SERIES}?fuel=diesel&fuel=coal&scenario=avg")

    assert problem(response, 400)["errors"] == [
        {
            "detail": "fuel: 'diesel' and 'coal' are given, and it takes one value",
            "parameter": "fuel",
        }
    ]


@pytest.mark.parametrize(
    ("parameters", "name", "text"),
    [
        ({"cursor": "abc"}, "cursor", "'abc' is not a cursor: use the next URL of the page before"),
        ({"limit": "0"}, "limit", "0 is not a whole number from 1 to 1000"),
    ],
)
def test_a_malformed_parameter_of_the_series_list_is_a_bad_request_naming_it(
    api: TestClient, parameters: dict[str, str], name: str, text: str
) -> None:
    response = api.get(FPOWERGEN_SERIES, params=parameters)

    assert problem(response, 400)["errors"] == [{"detail": f"{name}: {text}", "parameter": name}]


def series_id(code: str, **values: object) -> int:
    """The id of the one series of the ticker `code` with `values`."""
    [series] = series_of(code, values)
    return series.id


def points(client: TestClient, series: int, **parameters: str) -> dict[str, Any]:
    """The answer of the series' points route for the series `series`, with the query string
    `parameters`."""
    return body(client, f"/api/series/{series}/points", **parameters)


def queried(
    client: TestClient, code: str, body: dict[str, Any], **parameters: str
) -> dict[str, Any]:
    """The answer of the values route to the query `body` of the ticker `code`, with the query
    string `parameters`."""
    response = client.post(f"/api/tickers/{code}/values", params=parameters, json=body)
    assert response.status_code == 200, response.text
    answer: dict[str, Any] = response.json()
    return answer


def filtering_each_dimension(series: int) -> dict[str, Any]:
    """The body of a query that filters every dimension of the series' ticker to the series'
    value."""
    [found] = [
        each for code in ("FPOWERGEN", "FSOLARFC") for each in series_of(code) if each.id == series
    ]
    return {"dimensions": {name: value for name, value in found.dimensions.items()}}


def test_one_series_points_are_read_by_its_id(api: TestClient) -> None:
    diesel_of_site_s = series_id(
        "FPOWERGEN", power_plant="cl.site.s", fuel="diesel", scenario="avg"
    )

    answer = points(api, diesel_of_site_s)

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
    assert answer == queried(api, "FPOWERGEN", filtering_each_dimension(diesel_of_site_s))
    assert answer == points_as_json(query_series(diesel_of_site_s).read())


@pytest.mark.parametrize(
    "parameters",
    [
        {"from": "2026-01-01T01:00", "until": "2026-01-02T01:00"},
        {"until": "2026-01-02", "until_inclusive": "true"},
        {"from": "2026-01-01", "tz": "Pacific/Pago_Pago"},
        {"from": "2026-01-01T03:00Z", "until": "2026-01-02T03:00:00+00:00", "tz": "UTC"},
    ],
)
def test_a_series_points_are_read_over_a_range_in_a_time_zone_as_the_values_route_reads_them(
    api: TestClient, parameters: dict[str, str]
) -> None:
    site_t = series_id("FPOWERGEN", power_plant="cl.site.t")

    answer = points(api, site_t, **parameters)

    assert answer["records"]
    assert answer == queried(api, "FPOWERGEN", filtering_each_dimension(site_t), **parameters)


ISSUE_MODES: dict[str, tuple[dict[str, str], Any]] = {
    "known at now, by default": ({}, None),
    "known at now": ({"issue": "known_at"}, "known_at"),
    "known at an instant": ({"known_at": "2026-01-02T12:00"}, {"known_at": "2026-01-02T12:00"}),
    "at one issue": ({"issued_at": "2026-01-02T06:00"}, {"at": "2026-01-02T06:00"}),
    "every issue": ({"issue": "all"}, "all"),
}
"""Each issue mode, as the query string of the series' points route and as the issue of the
values route's body."""


@pytest.mark.parametrize(("parameters", "issue"), ISSUE_MODES.values(), ids=ISSUE_MODES.keys())
def test_a_double_axis_series_points_are_read_in_each_issue_mode(
    api: TestClient, parameters: dict[str, str], issue: Any
) -> None:
    forecast_of_site_s = series_id("FSOLARFC", power_plant="cl.site.s")
    query = filtering_each_dimension(forecast_of_site_s)
    if issue is not None:
        query["issue"] = issue

    answer = points(api, forecast_of_site_s, **parameters)

    assert answer["records"]
    assert answer == queried(api, "FSOLARFC", query)


def test_known_at_an_instant_reads_the_forecast_current_then(api: TestClient) -> None:
    forecast_of_site_s = series_id("FSOLARFC", power_plant="cl.site.s")

    answer = points(api, forecast_of_site_s, known_at="2026-01-02T12:00")

    assert answer["names"] == ["power_plant", "ref_ts", "value"]
    assert answer["records"] == [
        ["cl.site.s", "2026-01-02T00:00:00-03:00", 100.0],
        ["cl.site.s", "2026-01-02T12:00:00-03:00", 111.0],
        ["cl.site.s", "2026-01-03T00:00:00-03:00", 121.0],
    ]
    every_issue = points(api, forecast_of_site_s, issue="all", until="2026-01-02T12:01")
    assert every_issue["names"] == ["power_plant", "ref_ts", "issue_ts", "value"]
    assert every_issue["records"] == [
        ["cl.site.s", "2026-01-02T00:00:00-03:00", "2026-01-01T06:00:00-03:00", 100.0],
        ["cl.site.s", "2026-01-02T12:00:00-03:00", "2026-01-01T06:00:00-03:00", 110.0],
        ["cl.site.s", "2026-01-02T12:00:00-03:00", "2026-01-02T06:00:00-03:00", 111.0],
    ]


@pytest.mark.parametrize(
    "parameters",
    [
        {"issue": "all"},
        {"issue": "known_at"},
        {"known_at": "2026-01-02"},
        {"issued_at": "2026-01-02"},
    ],
)
def test_issue_options_on_a_single_axis_series_are_refused(
    api: TestClient, parameters: dict[str, str]
) -> None:
    site_t = series_id("FPOWERGEN", power_plant="cl.site.t")

    response = api.get(f"/api/series/{site_t}/points", params=parameters)

    assert problem(response, 422) == {
        "type": "about:blank",
        "title": HTTPStatus(422).phrase,  # Its phrase changed in Python 3.13.
        "status": 422,
        "detail": "the query of FPOWERGEN is refused",
        "errors": [
            {"detail": "FPOWERGEN is a single-axis ticker, so a query of it takes no issue mode"}
        ],
    }


@pytest.mark.usefixtures("generation")
def test_a_series_points_are_streamed_and_refused_over_the_point_cap(
    demo: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = capped(demo, monkeypatch, 3)
    diesel_of_site_s = series_id(
        "FPOWERGEN", power_plant="cl.site.s", fuel="diesel", scenario="avg"
    )
    url = f"/api/series/{diesel_of_site_s}/points"

    within = client.get(url, params={"until": "2026-01-02"})
    over = client.get(url)

    assert within.status_code == 200
    assert "content-length" not in within.headers  # Streamed: its length isn't known at first.
    assert len(within.json()["records"]) == 2
    assert problem(over, 413) == {
        "type": "about:blank",
        "title": HTTPStatus(413).phrase,  # Its phrase changed in Python 3.13.
        "status": 413,
        "detail": "the query of FPOWERGEN reads 4 rows, more than the 3 a response may hold"
        " (API_MAX_POINTS): narrow its range",  # A series' points can't be resampled.
        "errors": [
            {
                "detail": "the query of FPOWERGEN reads 4 rows, more than the 3 a response may"
                " hold (API_MAX_POINTS): narrow its range"
            }
        ],
    }


def test_an_unknown_series_is_not_found(api: TestClient) -> None:
    response = api.get("/api/series/999999/points")
    beyond = api.get(f"/api/series/{'9' * 30}/points")  # Beyond the ids the database holds.

    assert problem(beyond, 404)["detail"] == f"there is no series {'9' * 30}"

    assert problem(response, 404) == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
        "detail": "there is no series 999999",
        "errors": [{"detail": "there is no series 999999"}],
    }


def test_every_malformed_parameter_of_a_series_points_is_listed_in_a_bad_request(
    api: TestClient,
) -> None:
    response = api.get(
        "/api/series/one/points",
        params={"from": "soon", "until_inclusive": "yes", "issue": "latest", "known_at": "x"},
    )

    assert problem(response, 400) == {
        "type": "about:blank",
        "title": "Bad Request",
        "status": 400,
        "detail": "the parameters from, until_inclusive, issue, known_at and id are malformed",
        "errors": [
            {"detail": "from: 'soon' is not a date or an ISO timestamp", "parameter": "from"},
            {
                "detail": "until_inclusive: 'yes' is not true or false",
                "parameter": "until_inclusive",
            },
            {"detail": "issue: 'latest' is not known_at or all", "parameter": "issue"},
            {"detail": "known_at: 'x' is not a date or an ISO timestamp", "parameter": "known_at"},
            {"detail": "id: 'one' is not a series id, which is a whole number", "parameter": "id"},
        ],
    }


@pytest.mark.parametrize(
    ("parameters", "name", "text"),
    [
        (
            {"issue": "all", "known_at": "2026-01-02"},
            "known_at",
            "a read takes one issue mode, and issue states one already",
        ),
        (
            {"known_at": "2026-01-02", "issued_at": "2026-01-02T06:00"},
            "issued_at",
            "a read takes one issue mode, and known_at states one already",
        ),
        (
            {"issue": "known_at", "known_at": "2026-01-02", "issued_at": "2026-01-02T06:00"},
            "issued_at",
            # known_at is malformed, so it doesn't count.
            "a read takes one issue mode, and issue states one already",
        ),
    ],
)
def test_more_than_one_issue_mode_is_a_bad_request(
    api: TestClient, parameters: dict[str, str], name: str, text: str
) -> None:
    forecast_of_site_s = series_id("FSOLARFC", power_plant="cl.site.s")

    response = api.get(f"/api/series/{forecast_of_site_s}/points", params=parameters)

    found = problem(response, 400)
    assert {"detail": f"{name}: {text}", "parameter": name} in found["errors"]


ROUTES = {
    "/api/tickers": "Tickers",
    "/api/tickers/{code}": "Ticker",
    "/api/tickers/{code}/series": "SeriesPage",
    "/api/series/{id}/points": "Points",
}
"""The routes of tickers and series, each with its response model."""


def test_the_routes_are_described_with_their_parameters_and_response_models(
    api: TestClient,
) -> None:
    document = api.get("/openapi.json").json()

    def parameters(path: str) -> dict[str, tuple[str, bool, Any]]:
        operation = document["paths"][path]["get"]
        assert operation["description"]
        assert all(parameter["description"] for parameter in operation["parameters"])
        return {
            parameter["name"]: (parameter["in"], parameter["required"], parameter["schema"])
            for parameter in operation["parameters"]
        }

    for path, model in ROUTES.items():
        assert document["paths"][path]["get"]["responses"]["200"]["content"][
            "application/json"
        ] == {"schema": {"$ref": f"#/components/schemas/{model}"}}
    limit = {"type": "integer", "minimum": 1, "maximum": 1000, "default": 100}
    assert parameters("/api/tickers") == {
        "cursor": ("query", False, {"type": "string"}),
        "limit": ("query", False, limit),
    }
    assert parameters("/api/tickers/{code}") == {"code": ("path", True, {"type": "string"})}
    assert parameters("/api/tickers/{code}/series") == {
        "code": ("path", True, {"type": "string"}),
        "cursor": ("query", False, {"type": "string"}),
        "limit": ("query", False, limit),
        # An object in a query string: one parameter for each of its properties, as `fuel=diesel`.
        "dimensions": (
            "query",
            False,
            {"type": "object", "additionalProperties": {"type": "string"}},
        ),
    }
    assert parameters("/api/series/{id}/points") == {
        "id": ("path", True, {"type": "integer"}),
        "tz": ("query", False, {"type": "string"}),
        "from": ("query", False, {"type": "string"}),
        "until": ("query", False, {"type": "string"}),
        "until_inclusive": ("query", False, {"type": "boolean", "default": False}),
        "issue": ("query", False, {"type": "string", "enum": ["known_at", "all"]}),
        "known_at": ("query", False, {"type": "string"}),
        "issued_at": ("query", False, {"type": "string"}),
        "format": ("query", False, {"type": "string", "enum": ["json", "csv", "arrow", "parquet"]}),
    }
    schemas = document["components"]["schemas"]
    assert list(schemas["Ticker"]["properties"]) == list(GENERATION_DEFINITION)
    assert list(schemas["Dimension"]["properties"]) == ["name", "kind", "entity_type"]
    assert list(schemas["Series"]["properties"]) == ["id", "ticker", "dimensions"]


def test_with_time_series_off_the_ticker_and_series_routes_are_not_mounted(
    client: TestClient,
) -> None:
    for path in ("/api/tickers", "/api/tickers/FPOWERGEN", "/api/tickers/FPOWERGEN/series"):
        assert problem(client.get(path), 404)["detail"] == f"no route matches {path}"
    assert problem(client.get("/api/series/1/points"), 404)["detail"] == (
        "no route matches /api/series/1/points"
    )
    document = client.get("/openapi.json").json()
    assert not [path for path in document["paths"] if path in ROUTES]
    assert not {"Ticker", "SeriesPage", "Points"} & set(document["components"]["schemas"])


PARITY = [
    "/api/tickers",
    "/api/tickers?limit=1",
    "/api/tickers?cursor=abc",
    "/api/tickers/FSOLARFC",
    "/api/tickers/FNOTHING",
    "/api/tickers/FPOWERGEN/series?fuel=diesel&limit=2",
    "/api/tickers/FPOWERGEN/series?colour=red",
    "/api/series/1/points?from=2026-01-01&tz=UTC",
    "/api/series/1/points?issue=all",
    "/api/series/999999/points",
]
"""Requests to send to the ASGI and the WSGI applications. Series 1 is the first series the
`generation` fixture writes."""


@pytest.mark.parametrize("url", PARITY)
def test_the_wsgi_application_answers_the_ticker_and_series_routes_as_the_asgi_application(
    api: TestClient, wsgi_client: httpx2.Client, url: str
) -> None:
    asgi = api.get(url)

    wsgi = wsgi_client.get(url)

    assert wsgi.status_code == asgi.status_code
    assert wsgi.headers["content-type"] == asgi.headers["content-type"]
    assert wsgi.content == asgi.content
