"""Aliases over HTTP: an API caller resolves another system's code for an entity to the entity it
meant at an instant, on the test project's registry with the grid operator's dataset, test.grid.

Each answer is the entity that M1's alias read gives at the same instant, as the entity route
answers it. The story is the grid operator's code 101 (scheme `cl.cen`), which named machine m1
until site S took it over on 2020-07-01, and Chillán's CUT code (scheme `cl.cut`), 08401 until
2018-09-06. Plain dates are local days in America/Santiago, the demo project's TIME_ZONE.
"""

from __future__ import annotations

from typing import Any

import pytest
from starlette.testclient import TestClient

from combupy.models import EntityType
from tests.testproject.models import Commune, Machine, Site

pytestmark = pytest.mark.usefixtures("grid_data")


def resolved(client: TestClient, path: str, as_of: str) -> dict[str, Any]:
    """The entity the alias at `path` resolves to, as of `as_of`."""
    response = client.get(path, params={"as_of": as_of})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/json"
    body: dict[str, Any] = response.json()
    return body


def as_entity_route_answers(client: TestClient, entity: EntityType | None, as_of: str) -> Any:
    """`entity`, as M1's alias read gave it, as the entity route answers it as of `as_of`."""
    assert entity is not None
    return client.get(f"/api/entities/{entity.id}", params={"as_of": as_of}).json()


def test_an_alias_resolves_to_the_entity_its_code_meant_before_and_after_the_code_moved(
    client: TestClient,
) -> None:
    before = resolved(client, "/api/aliases/cl.cen/101", "2020-06-30")
    after = resolved(client, "/api/aliases/cl.cen/101", "2020-07-01")

    assert (before["key"], before["type"]) == ("cl.machine.m1", "machine")
    assert (after["key"], after["type"]) == ("cl.site.s", "site")
    assert after["attributes"] == {"capacity_mw": "130", "status": "operating"}
    m1 = Machine.objects.as_of("2020-06-30").by_alias("cl.cen", "101")
    site_s = Site.objects.as_of("2020-07-01").by_alias("cl.cen", "101")
    assert before == as_entity_route_answers(client, m1, "2020-06-30")
    assert after == as_entity_route_answers(client, site_s, "2020-07-01")


def test_a_code_that_changed_resolves_only_while_it_held(client: TestClient) -> None:
    old_code = resolved(client, "/api/aliases/cl.cut/08401", "2018-09-05")
    new_code = resolved(client, "/api/aliases/cl.cut/16101", "2018-09-06")

    chillan = Commune.objects.as_of("2018-09-05").by_alias("cl.cut", "08401")
    assert old_code == as_entity_route_answers(client, chillan, "2018-09-05")
    assert new_code["key"] == old_code["key"] == "cl.commune.chillan"


def test_a_code_with_a_slash_resolves_as_the_last_part_of_the_path(client: TestClient) -> None:
    site_t = resolved(client, "/api/aliases/cl.cen/T%2F1", "2020-01-01")
    unencoded = resolved(client, "/api/aliases/cl.cen/T/1", "2020-01-01")

    assert site_t["key"] == "cl.site.t"
    assert unencoded == site_t


@pytest.mark.parametrize(
    ("path", "as_of", "detail"),
    [
        (
            "/api/aliases/cl.cut/08401",
            "2018-09-06",
            "cl.cut 08401 meant no entity as of 2018-09-06T03:00:00+00:00",
        ),
        (
            "/api/aliases/cl.cen/101",
            "2015-02-28",
            "cl.cen 101 meant no entity as of 2015-02-28T03:00:00+00:00",
        ),
        (
            "/api/aliases/cl.unknown/101",
            "2020-07-01",
            "cl.unknown 101 meant no entity as of 2020-07-01T04:00:00+00:00",
        ),
    ],
)
def test_a_code_that_meant_no_entity_then_is_not_found(
    client: TestClient, path: str, as_of: str, detail: str
) -> None:
    response = client.get(path, params={"as_of": as_of})

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json() == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
        "detail": detail,
        "errors": [{"detail": detail}],
    }


def test_tz_gives_the_zone_of_the_as_of_instant_and_of_the_answer(client: TestClient) -> None:
    """The code moved at the start of 2020-07-01 in Chile, 04:00 UTC."""

    def in_utc(as_of: str) -> Any:
        response = client.get("/api/aliases/cl.cen/101", params={"as_of": as_of, "tz": "UTC"})
        assert response.status_code == 200, response.text
        return response.json()

    last_minute_in_chile = resolved(client, "/api/aliases/cl.cen/101", "2020-06-30T23:59:00")

    assert last_minute_in_chile["key"] == "cl.machine.m1"
    assert in_utc("2020-07-01T03:59:00")["key"] == "cl.machine.m1"
    assert in_utc("2020-07-01T04:00:00")["key"] == "cl.site.s"
    assert in_utc("2020-07-01T04:00:00")["lifetime"] == {
        "from": "2014-06-01T04:00:00+00:00",
        "to": None,
    }


def test_a_malformed_as_of_is_a_bad_request(client: TestClient) -> None:
    response = client.get("/api/aliases/cl.cen/101", params={"as_of": "soon"})

    assert response.status_code == 400
    assert response.json()["errors"] == [
        {"detail": "as_of: 'soon' is not a date or an ISO timestamp", "parameter": "as_of"}
    ]


def test_the_alias_route_is_described_with_its_parameters_and_response_model(
    client: TestClient,
) -> None:
    document = client.get("/openapi.json").json()

    operation = document["paths"]["/api/aliases/{scheme}/{code}"]["get"]
    assert operation["description"]
    assert operation["responses"]["200"]["content"] == {
        "application/json": {"schema": {"$ref": "#/components/schemas/Entity"}}
    }
    assert [(p["name"], p["in"], p["required"], p["schema"]) for p in operation["parameters"]] == [
        ("scheme", "path", True, {"type": "string"}),
        ("code", "path", True, {"type": "string"}),
        ("tz", "query", False, {"type": "string"}),
        ("as_of", "query", False, {"type": "string"}),
    ]
    assert all(parameter["description"] for parameter in operation["parameters"])
