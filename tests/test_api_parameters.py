"""The parameters every read shares, over HTTP: an API caller pages a list with `cursor` and
`limit`, reads as of an instant with `as_of`, chooses the time zone with `tz`, and gets a 400
problem naming each malformed parameter.

The reads are those of the entities of the test project's registry. Plain dates are local days in
America/Santiago, the demo project's TIME_ZONE.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from starlette.testclient import TestClient

from combupy.query import entities
from combupy.web import get_asgi_application
from tests.support import Project

pytestmark = pytest.mark.usefixtures("project_data")

ENTITY_LIST = "/api/entity-types/admin_area/entities"

OUT_OF_RANGE = "is out of range: an instant is between the years 1 and 9999, in UTC"
"""What an instant beyond those a timestamp holds is, after its text."""


def test_walking_next_gives_every_entity_once_in_id_order(client: TestClient) -> None:
    every = sorted(entities("admin_area").as_of("2020-01-01"), key=lambda area: area.id)
    assert {area.key for area in every} == {
        "cl",
        "cl.region.biobio",
        "cl.region.nuble",
        "cl.province.diguillin",
        "cl.commune.chillan",
        "cl.commune.pinto",
    }

    pages: list[list[dict[str, Any]]] = []
    url: str | None = f"{ENTITY_LIST}?as_of=2020-01-01&limit=2"
    while url is not None:
        response = client.get(url)
        assert response.status_code == 200, response.text
        pages.append(response.json()["results"])
        url = response.json()["next"]

    assert [len(page) for page in pages] == [2, 2, 2]  # The last page is full, and the last.
    assert [area["id"] for page in pages for area in page] == [area.id for area in every]


def test_next_keeps_the_other_parameters_and_reads_the_first_page_s_instant(
    client: TestClient,
) -> None:
    before = datetime.now(UTC)
    first = client.get(ENTITY_LIST, params={"limit": "1", "tz": "Asia/Tokyo", "key": "cl"})
    after = datetime.now(UTC)
    assert first.json()["next"] is None  # One entity has the key: one page.

    response = client.get(ENTITY_LIST, params={"limit": "2", "tz": "Asia/Tokyo"})

    url = urlsplit(response.json()["next"])
    query = parse_qs(url.query)
    assert (url.scheme, url.netloc, url.path) == ("http", "testserver", ENTITY_LIST)
    assert set(query) == {"limit", "tz", "cursor", "as_of"}
    assert (query["limit"], query["tz"]) == (["2"], ["Asia/Tokyo"])
    [as_of] = query["as_of"]
    assert as_of.endswith("+09:00")
    assert before <= datetime.fromisoformat(as_of) <= after + timedelta(seconds=30)
    second = client.get(response.json()["next"]).json()
    assert second["next"] is not None
    assert parse_qs(urlsplit(second["next"]).query)["as_of"] == [as_of]


def keys(response: Any) -> list[str]:
    """The keys of the entities on a page."""
    assert response.status_code == 200, response.text
    return sorted(entity["key"] for entity in response.json()["results"])


def test_tz_gives_the_offset_of_the_response_s_timestamps(client: TestClient) -> None:
    m2 = entities("machine").as_of("2020-06-30").get(key="cl.machine.m2")

    local = client.get(f"/api/entities/{m2.id}", params={"as_of": "2020-06-30"})
    in_utc = client.get(f"/api/entities/{m2.id}", params={"as_of": "2020-06-30", "tz": "UTC"})
    in_tokyo = client.get(
        f"/api/entities/{m2.id}", params={"as_of": "2020-06-30", "tz": "Asia/Tokyo"}
    )

    assert local.json()["lifetime"] == {
        "from": "2010-01-01T00:00:00-03:00",
        "to": "2024-07-01T00:00:00-04:00",
    }
    assert in_utc.json()["lifetime"] == {
        "from": "2010-01-01T03:00:00+00:00",
        "to": "2024-07-01T04:00:00+00:00",
    }
    assert in_tokyo.json()["lifetime"] == {
        "from": "2010-01-01T12:00:00+09:00",
        "to": "2024-07-01T13:00:00+09:00",
    }


def test_tz_gives_the_zone_a_plain_date_as_of_is_read_in(client: TestClient) -> None:
    """Ñuble's region exists from the start of 2018-09-06 in Chile, 03:00 UTC."""
    regions = "/api/entity-types/region/entities"

    in_chile = client.get(regions, params={"as_of": "2018-09-06"})
    in_utc = client.get(regions, params={"as_of": "2018-09-06", "tz": "UTC"})
    in_tokyo = client.get(regions, params={"as_of": "2018-09-06T11:59:00", "tz": "Asia/Tokyo"})
    at_noon_in_tokyo = client.get(
        regions, params={"as_of": "2018-09-06T12:00:00", "tz": "Asia/Tokyo"}
    )
    with_an_offset = client.get(
        regions, params={"as_of": "2018-09-06T00:00:00-03:00", "tz": "Asia/Tokyo"}
    )

    assert keys(in_chile) == ["cl.region.biobio", "cl.region.nuble"]
    assert keys(in_utc) == ["cl.region.biobio"]
    assert keys(in_tokyo) == ["cl.region.biobio"]
    assert keys(at_noon_in_tokyo) == ["cl.region.biobio", "cl.region.nuble"]
    assert keys(with_an_offset) == ["cl.region.biobio", "cl.region.nuble"]


@pytest.mark.parametrize(
    ("path", "parameters", "name", "problem"),
    [
        (
            ENTITY_LIST,
            {"as_of": "2020-13-01"},
            "as_of",
            "'2020-13-01' is not a date or an ISO timestamp",
        ),
        (
            ENTITY_LIST,
            {"as_of": "yesterday"},
            "as_of",
            "'yesterday' is not a date or an ISO timestamp",
        ),
        (
            ENTITY_LIST,
            {"as_of": "2020-01-01T00:00:00 00:00"},  # As `+00:00`, unencoded in a URL, reads.
            "as_of",
            "'2020-01-01T00:00:00 00:00' is not a date or an ISO timestamp (a + in a query string"
            " reads as a space: write it as %2B)",
        ),
        (
            ENTITY_LIST,
            {"as_of": "0001-01-01T00:00:00+14:00"},
            "as_of",
            f"'0001-01-01T00:00:00+14:00' {OUT_OF_RANGE}",
        ),
        (
            ENTITY_LIST,
            {"as_of": "0001-01-01", "tz": "Asia/Tokyo"},  # Year 0, in UTC.
            "as_of",
            f"'0001-01-01' {OUT_OF_RANGE}",
        ),
        (ENTITY_LIST, {"tz": "Mars/Olympus"}, "tz", "'Mars/Olympus' is not a known time zone"),
        (ENTITY_LIST, {"tz": ""}, "tz", "'' is not a known time zone"),
        (ENTITY_LIST, {"limit": "1001"}, "limit", "1001 is not a whole number from 1 to 1000"),
        (ENTITY_LIST, {"limit": "0"}, "limit", "0 is not a whole number from 1 to 1000"),
        (ENTITY_LIST, {"limit": "ten"}, "limit", "'ten' is not a whole number from 1 to 1000"),
        (
            ENTITY_LIST,
            {"cursor": "abc"},
            "cursor",
            "'abc' is not a cursor: use the next URL of the page before",
        ),
        (  # A cursor made by hand, of an id beyond a bigint: [9223372036854775808].
            ENTITY_LIST,
            {"cursor": "WzkyMjMzNzIwMzY4NTQ3NzU4MDhd"},
            "cursor",
            "'WzkyMjMzNzIwMzY4NTQ3NzU4MDhd' is not a cursor: use the next URL of the page before",
        ),
        (
            "/api/entities/cl.site.s",
            {},
            "id",
            "'cl.site.s' is not an entity id, which is a whole number",
        ),
        ("/api/entities/1", {"as_of": "2020"}, "as_of", "'2020' is not a date or an ISO timestamp"),
    ],
)
def test_a_malformed_parameter_is_a_bad_request_naming_it(
    client: TestClient, path: str, parameters: dict[str, str], name: str, problem: str
) -> None:
    response = client.get(path, params=parameters)

    assert response.status_code == 400
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json() == {
        "type": "about:blank",
        "title": "Bad Request",
        "status": 400,
        "detail": f"the parameter {name} is malformed",
        "errors": [{"detail": f"{name}: {problem}", "parameter": name}],
    }


def test_a_parameter_given_more_than_once_is_a_bad_request_naming_it(client: TestClient) -> None:
    response = client.get(f"{ENTITY_LIST}?key=cl&key=cl.region.nuble&limit=1&limit=2&tz=UTC")

    assert response.status_code == 400
    assert response.json()["detail"] == "the parameters key and limit are malformed"
    assert response.json()["errors"] == [
        {
            "detail": "key: 'cl' and 'cl.region.nuble' are given, and it takes one value",
            "parameter": "key",
        },
        {"detail": "limit: '1' and '2' are given, and it takes one value", "parameter": "limit"},
    ]


def test_every_malformed_parameter_is_listed(client: TestClient) -> None:
    response = client.get(
        ENTITY_LIST,
        params={"as_of": "soon", "tz": "Nowhere", "limit": "5000", "cursor": "?", "key": "cl"},
    )

    assert response.status_code == 400
    body = response.json()
    assert body["detail"] == "the parameters cursor, limit, tz and as_of are malformed"
    assert body["errors"] == [
        {
            "detail": "cursor: '?' is not a cursor: use the next URL of the page before",
            "parameter": "cursor",
        },
        {"detail": "limit: 5000 is not a whole number from 1 to 1000", "parameter": "limit"},
        {"detail": "tz: 'Nowhere' is not a known time zone", "parameter": "tz"},
        {"detail": "as_of: 'soon' is not a date or an ISO timestamp", "parameter": "as_of"},
    ]


def test_the_page_limits_are_the_project_s_settings(
    demo: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COMBUPY_API_PAGE_LIMIT", "2")
    monkeypatch.setenv("COMBUPY_API_MAX_PAGE_LIMIT", "3")
    client = TestClient(get_asgi_application())

    default = client.get(ENTITY_LIST, params={"as_of": "2020-01-01"})
    most = client.get(ENTITY_LIST, params={"as_of": "2020-01-01", "limit": "3"})
    too_many = client.get(ENTITY_LIST, params={"as_of": "2020-01-01", "limit": "4"})

    assert len(default.json()["results"]) == 2
    assert len(most.json()["results"]) == 3
    assert too_many.status_code == 400
    assert too_many.json()["errors"] == [
        {"detail": "limit: 4 is not a whole number from 1 to 3", "parameter": "limit"}
    ]
