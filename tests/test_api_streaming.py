"""Streaming points, and the point cap: an API caller asks the values route for a range larger than
a batch, and its points arrive as they are read, the same points `read_points` reads. A query that
reads more rows than the point cap (API_MAX_POINTS) is refused before any point is sent, with its
row count and the cap, so that the caller narrows its range or resamples it.

The story is the hourly generation of sites S and T of the test project (`FPOWERGEN`) from coal and
diesel, over the first 25 days of 2026 in America/Santiago, the demo project's TIME_ZONE.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime, timedelta
from http import HTTPStatus
from typing import Any

import httpx2
import pytest
from starlette.testclient import TestClient

from combupy.registry import Registry
from combupy.timeseries import create_ticker, write_points
from combupy.web import get_asgi_application, get_wsgi_application
from tests.support import Project
from tests.test_api_values import python
from tests.test_points import GENERATION, SANTIAGO, point

FPOWERGEN = "/api/tickers/FPOWERGEN/values"
HOURS = 600
"""How many hours of generation each series has."""
BATCH = 1000
"""How many records an answer of points sends at a time, as the HTTP API's topic guide says."""


@pytest.fixture
def hourly(timeseries: str, project_data: Registry) -> None:
    """Sites S's and T's hourly generation from coal and diesel over the first 25 days of 2026."""
    create_ticker(GENERATION)
    start = datetime(2026, 1, 1, tzinfo=SANTIAGO)
    write_points(
        "FPOWERGEN",
        [
            point(plant, fuel, start + timedelta(hours=hour), float(hour))
            for plant in ("cl.site.s", "cl.site.t")
            for fuel in ("coal", "diesel")
            for hour in range(HOURS)
        ],
    )


@pytest.fixture
def api(hourly: None, client: TestClient) -> TestClient:
    """A client of the demo project's application, built with time series on, once the points
    are written."""
    return client


QUERIES = {
    "long": {"dimensions": {"power_plant": "keep", "fuel": "keep", "scenario": "avg"}},
    "wide": {"dimensions": {"power_plant": "keep", "fuel": "pivot", "scenario": "avg"}},
}
"""Queries of every point, in the long format (2,400 rows) and in the wide format (1,200)."""


@pytest.mark.parametrize("body", QUERIES.values(), ids=QUERIES.keys())
def test_a_range_larger_than_a_batch_arrives_in_parts_and_holds_the_points_read_points_reads(
    api: TestClient, body: dict[str, Any]
) -> None:
    with api.stream("POST", FPOWERGEN, json=body) as response:
        parts = list(response.iter_raw())

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert "content-length" not in response.headers  # Its length isn't known when it starts.
    assert len(parts) > 2
    answer = json.loads(b"".join(parts))
    assert len(answer["records"]) > BATCH
    assert answer == python("FPOWERGEN", body)


def test_the_points_head_the_answer_before_its_records(api: TestClient) -> None:
    with api.stream("POST", FPOWERGEN, json=QUERIES["wide"]) as response:
        first = next(response.iter_raw())

    assert first == (
        b'{"ticker":"FPOWERGEN","time_zone":"America/Santiago","value_type":"float",'
        b'"names":["power_plant","scenario","ref_ts","coal","diesel"],'
        b'"columns":{"coal":{"fuel":"coal"},"diesel":{"fuel":"diesel"}},"records":['
    )


def test_a_query_that_reads_no_points_answers_no_records(api: TestClient) -> None:
    response = api.post(FPOWERGEN, params={"from": "2027-01-01"}, json=QUERIES["wide"])

    assert response.status_code == 200
    assert response.json() == {
        "ticker": "FPOWERGEN",
        "time_zone": "America/Santiago",
        "value_type": "float",
        "names": ["power_plant", "scenario", "ref_ts"],
        "columns": {},
        "records": [],
    }


SIX_HOURS = {"from": "2026-01-01T00:00", "until": "2026-01-01T06:00"}
"""The first six hours of January 1."""
DIESEL_OF_SITE_S = {"dimensions": {"power_plant": "cl.site.s", "fuel": "diesel", "scenario": "avg"}}
"""A query of six rows over `SIX_HOURS`."""
SITE_S_BY_FUEL = {"dimensions": {"power_plant": "cl.site.s", "fuel": "pivot", "scenario": "avg"}}
"""A query of six rows of two points each over `SIX_HOURS`."""


def capped(demo: Project, monkeypatch: pytest.MonkeyPatch, cap: int) -> TestClient:
    """A client of the demo project's application, with the point cap `cap`."""
    monkeypatch.setenv("COMBUPY_API_MAX_POINTS", str(cap))
    return TestClient(get_asgi_application())


@pytest.mark.usefixtures("hourly")
@pytest.mark.parametrize("body", [DIESEL_OF_SITE_S, SITE_S_BY_FUEL], ids=["long", "wide"])
def test_a_query_over_the_point_cap_is_refused_with_its_row_count_and_the_cap(
    demo: Project, monkeypatch: pytest.MonkeyPatch, body: dict[str, Any]
) -> None:
    client = capped(demo, monkeypatch, 5)

    response = client.post(FPOWERGEN, params=SIX_HOURS, json=body)

    assert response.status_code == 413
    assert response.headers["content-type"] == "application/problem+json"
    detail = (
        "the query of FPOWERGEN reads 6 rows, more than the 5 a response may hold"
        " (API_MAX_POINTS): narrow its range, or resample it"
    )
    assert response.json() == {
        "type": "about:blank",
        "title": HTTPStatus(413).phrase,  # Its phrase changed in Python 3.13.
        "status": 413,
        "detail": detail,
        "errors": [{"detail": detail}],
    }


@pytest.mark.usefixtures("hourly")
@pytest.mark.parametrize("body", [DIESEL_OF_SITE_S, SITE_S_BY_FUEL], ids=["long", "wide"])
def test_a_query_at_the_point_cap_is_answered(
    demo: Project, monkeypatch: pytest.MonkeyPatch, body: dict[str, Any]
) -> None:
    client = capped(demo, monkeypatch, 6)

    response = client.post(FPOWERGEN, params=SIX_HOURS, json=body)

    assert response.status_code == 200
    assert len(response.json()["records"]) == 6
    assert response.json() == python(
        "FPOWERGEN", body, **{"from": SIX_HOURS["from"]}, until=SIX_HOURS["until"]
    )


@pytest.mark.usefixtures("hourly")
def test_an_invalid_query_over_the_cap_is_refused_as_invalid(
    demo: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = capped(demo, monkeypatch, 5)

    response = client.post(FPOWERGEN, json={"dimensions": {"power_plant": "keep"}})

    assert response.status_code == 422


@pytest.fixture
def one_connection(demo: Project, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """A client of the demo project's application, with a pool of one connection to the
    database, which a request waits a second for at most."""
    monkeypatch.setenv("COMBUPY_DATABASE_POOL_SIZE", "1")
    monkeypatch.setenv("COMBUPY_DATABASE_POOL_MAX_OVERFLOW", "0")
    monkeypatch.setenv("COMBUPY_DATABASE_POOL_TIMEOUT", "1")
    monkeypatch.setenv("COMBUPY_API_MAX_POINTS", "6")
    return TestClient(get_asgi_application())


@pytest.mark.usefixtures("hourly")
@pytest.mark.filterwarnings("error")  # Such as psycopg's, for a cursor left to the collector.
def test_a_streamed_answer_gives_its_connection_back_however_it_ends(
    one_connection: TestClient,
) -> None:
    client = one_connection
    finished = client.post(FPOWERGEN, params=SIX_HOURS, json=DIESEL_OF_SITE_S)
    refused = client.post(FPOWERGEN, json=DIESEL_OF_SITE_S)  # Over the cap.
    with client.stream("POST", FPOWERGEN, params=SIX_HOURS, json=SITE_S_BY_FUEL) as response:
        next(response.iter_raw())  # The caller hangs up after the first part.

    after = client.post(FPOWERGEN, params=SIX_HOURS, json=DIESEL_OF_SITE_S)

    assert [finished.status_code, refused.status_code, after.status_code] == [200, 413, 200]


@pytest.mark.usefixtures("hourly")
@pytest.mark.parametrize(
    ("parameters", "body"),
    [({}, QUERIES["wide"]), (SIX_HOURS, DIESEL_OF_SITE_S), ({}, DIESEL_OF_SITE_S)],
    ids=["streamed", "at the cap", "over the cap"],
)
def test_the_wsgi_application_streams_and_caps_points_as_the_asgi_application(
    demo: Project,
    monkeypatch: pytest.MonkeyPatch,
    parameters: dict[str, str],
    body: dict[str, Any],
) -> None:
    monkeypatch.setenv("COMBUPY_API_MAX_POINTS", "1200")
    clients: list[Callable[[], httpx2.Client]] = [
        lambda: TestClient(get_asgi_application()),
        lambda: httpx2.Client(
            transport=httpx2.WSGITransport(app=get_wsgi_application()),
            base_url="http://testserver",
        ),
    ]

    asgi, wsgi = (make().post(FPOWERGEN, params=parameters, json=body) for make in clients)

    assert wsgi.status_code == asgi.status_code
    assert wsgi.headers["content-type"] == asgi.headers["content-type"]
    assert wsgi.content == asgi.content
