"""Tickers and series over HTTP: an API caller lists the tickers and reads one ticker's definition,
lists a ticker's series filtered by dimension values, and reads one series' points by its id,
each as the Python API reads them.

The story is the one of the values route (`test_api_values`): the hourly generation of sites S and
T of the test project (`FPOWERGEN`), at 00:00 and 01:00 on January 1 and 2, 2026, site S's solar
forecast (`FSOLARFC`), run at 06:00 on January 1, 2 and 3, and the plants' status (`FSTATUS`),
which holds text. Plain dates are local days in America/Santiago, the demo project's TIME_ZONE.
"""

from __future__ import annotations

from typing import Any

import pytest
from starlette.testclient import TestClient

from combupy.query import entities
from combupy.timeseries import Series, Ticker, series_of, tickers
from tests.test_api_values import api, generation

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
