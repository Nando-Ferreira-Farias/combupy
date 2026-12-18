"""Relations over HTTP: an API caller reads a relation's versions in force at an instant, each with
its dataset, keeps those that name an entity, and pages through them, on the test project's
registry with the grid operator's dataset, test.grid.

Relations have no priority, so every dataset's version comes back, in the order of M1's relation
reads: by their entities' keys, then in the order datasets win. The story is the `supply`
relation: machine m1 supplies site S, all of its output as test.sample says and 0.8 of it as
test.grid says, and m2 supplies site T as test.grid says, until m2 ends on 2024-07-01. Plain
dates are local days in America/Santiago, the demo project's TIME_ZONE.
"""

from __future__ import annotations

import base64
import dataclasses
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from starlette.testclient import TestClient

from combupy.models import Relation
from combupy.periods import Period
from combupy.query import entities
from combupy.relations import relation
from tests.support import GRID

pytestmark = pytest.mark.usefixtures("grid_data")

SUPPLIES = "/api/relations/supply/versions"
SANTIAGO = ZoneInfo("America/Santiago")

SAMPLE = {
    "key": "test.sample",
    "kind": "curated",
    "priority": 10,
    "timezone": "America/Santiago",
    "description": "Biobío and Ñuble around the 2018 split, and two sites with their machines.",
}
GRID_DATASET = dataclasses.asdict(GRID.dataset)


def as_json(version: Relation) -> dict[str, Any]:
    """A supply version read through the Python API, as the HTTP API answers it."""

    def instant(period: Period) -> dict[str, str | None]:
        return {
            end: None if value is None else value.astimezone(SANTIAGO).isoformat()
            for end, value in (("from", period.start), ("to", period.end))
        }

    share = version.share  # type: ignore[attr-defined]
    assert isinstance(share, Decimal)
    return {
        "dataset": dataclasses.asdict(version.dataset),
        "period": instant(version.period),
        "entities": {"machine": version.machine, "site": version.site},  # type: ignore[attr-defined]
        "columns": {"share": str(share)},
    }


def page(client: TestClient, **parameters: str) -> dict[str, Any]:
    """The body of a page of supply versions, read with `parameters`."""
    response = client.get(SUPPLIES, params=parameters)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/json"
    body: dict[str, Any] = response.json()
    return body


def entity_id(key: str) -> str:
    """The numeric id of the facility `key`, as a query parameter."""
    return str(entities("facility").as_of("2020-01-01").get(key=key).id)


def test_every_dataset_s_version_in_force_comes_with_its_dataset(client: TestClient) -> None:
    body = page(client, as_of="2020-01-01")

    assert body == {
        "results": [
            {
                "dataset": SAMPLE,
                "period": {"from": "2015-03-01T00:00:00-03:00", "to": None},
                "entities": {"machine": "cl.machine.m1", "site": "cl.site.s"},
                "columns": {"share": "1"},
            },
            {
                "dataset": GRID_DATASET,
                "period": {"from": "2018-01-01T00:00:00-03:00", "to": None},
                "entities": {"machine": "cl.machine.m1", "site": "cl.site.s"},
                "columns": {"share": "0.8"},
            },
            {
                "dataset": GRID_DATASET,
                "period": {"from": "2018-01-01T00:00:00-03:00", "to": "2024-07-01T00:00:00-04:00"},
                "entities": {"machine": "cl.machine.m2", "site": "cl.site.t"},
                "columns": {"share": "1"},
            },
        ],
        "next": None,
    }
    assert body["results"] == [as_json(v) for v in relation("supply").as_of("2020-01-01")]


def test_the_versions_in_force_are_those_of_the_as_of_instant(client: TestClient) -> None:
    before_the_grid = page(client, as_of="2017-12-31")["results"]
    after_m2_ended = page(client, as_of="2024-07-01")["results"]

    assert [version["dataset"]["key"] for version in before_the_grid] == ["test.sample"]
    assert [(v["entities"]["machine"], v["dataset"]["key"]) for v in after_m2_ended] == [
        ("cl.machine.m1", "test.sample"),
        ("cl.machine.m1", "test.grid"),
    ]


def test_an_entity_keeps_the_versions_that_name_it_in_any_entity_column(
    client: TestClient,
) -> None:
    naming_site_s = page(client, as_of="2020-01-01", entity=entity_id("cl.site.s"))
    naming_m1 = page(client, as_of="2020-01-01", entity=entity_id("cl.machine.m1"))
    naming_m2 = page(client, as_of="2020-01-01", entity=entity_id("cl.machine.m2"))
    chillan = entities("commune").get(key="cl.commune.chillan")
    naming_chillan = page(client, as_of="2020-01-01", entity=str(chillan.id))

    m1_supplies = [
        ("cl.machine.m1", "cl.site.s", "test.sample"),
        ("cl.machine.m1", "cl.site.s", "test.grid"),
    ]

    def supplies(body: dict[str, Any]) -> list[tuple[str, str, str]]:
        return [
            (v["entities"]["machine"], v["entities"]["site"], v["dataset"]["key"])
            for v in body["results"]
        ]

    assert supplies(naming_site_s) == m1_supplies
    assert supplies(naming_m1) == m1_supplies
    assert supplies(naming_m2) == [("cl.machine.m2", "cl.site.t", "test.grid")]
    assert naming_chillan == {"results": [], "next": None}
    for unknown in ["999999", str(2**63)]:  # The second, beyond a bigint.
        assert page(client, as_of="2020-01-01", entity=unknown) == {"results": [], "next": None}
    site_s = entities("site").get(key="cl.site.s")
    read = relation("supply").as_of("2020-01-01").naming(site_s.id)
    assert naming_site_s["results"] == [as_json(version) for version in read]


@pytest.mark.parametrize("limit", ["1", "2"])
def test_walking_next_gives_every_version_once_in_order(client: TestClient, limit: str) -> None:
    every = [as_json(version) for version in relation("supply").as_of("2020-01-01")]
    assert len(every) == 3

    pages: list[list[dict[str, Any]]] = []
    url: str | None = f"{SUPPLIES}?as_of=2020-01-01&limit={limit}"
    while url is not None:
        response = client.get(url)
        assert response.status_code == 200, response.text
        pages.append(response.json()["results"])
        url = response.json()["next"]

    assert [len(page) for page in pages] == ([1, 1, 1] if limit == "1" else [2, 1])
    assert [version for page in pages for version in page] == every


def test_walking_next_of_an_entity_s_versions_keeps_the_entity(client: TestClient) -> None:
    site_s = entity_id("cl.site.s")

    first = page(client, as_of="2020-01-01", entity=site_s, limit="1")
    second = client.get(first["next"]).json()

    assert [version["dataset"]["key"] for version in first["results"]] == ["test.sample"]
    assert second == {"results": [page(client, as_of="2020-01-01")["results"][1]], "next": None}


def problem_of(response: Any) -> dict[str, Any]:
    """The problem body of an error response, with its one problem."""
    assert response.headers["content-type"] == "application/problem+json"
    body: dict[str, Any] = response.json()
    assert body["status"] == response.status_code
    [_] = body["errors"]
    return body


def test_an_unknown_relation_is_not_found(client: TestClient) -> None:
    response = client.get("/api/relations/ownership/versions")

    assert response.status_code == 404
    assert problem_of(response)["detail"] == "there is no relation ownership"
    assert problem_of(response)["errors"] == [{"detail": "there is no relation ownership"}]


PRIORITY_BEYOND = (
    base64.urlsafe_b64encode(b'["cl.machine.m1","cl.site.s",1180591620717411303424,"test.grid"]')
    .decode()
    .rstrip("=")
)
"""A cursor made by hand, as a page's is, of a position whose priority is 2**70."""
NOT_A_CURSOR = "is not a cursor: use the next URL of the page before"


@pytest.mark.parametrize(
    ("parameters", "name", "problem"),
    [
        (
            {"entity": "cl.site.s"},
            "entity",
            "'cl.site.s' is not an entity id, which is a whole number",
        ),
        ({"cursor": "abc"}, "cursor", "'abc' is not a cursor: use the next URL of the page before"),
        # The cursor of an entity list: a numeric id, not a supply version's position.
        (
            {"cursor": "WzVd"},
            "cursor",
            "'WzVd' is not a cursor: use the next URL of the page before",
        ),
        ({"limit": "0"}, "limit", "0 is not a whole number from 1 to 1000"),
        # A cursor made by hand, whose priority is beyond a dataset's.
        ({"cursor": PRIORITY_BEYOND}, "cursor", f"{PRIORITY_BEYOND!r} {NOT_A_CURSOR}"),
    ],
)
def test_a_malformed_parameter_is_a_bad_request_naming_it(
    client: TestClient, parameters: dict[str, str], name: str, problem: str
) -> None:
    response = client.get(SUPPLIES, params=parameters)

    assert response.status_code == 400
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json() == {
        "type": "about:blank",
        "title": "Bad Request",
        "status": 400,
        "detail": f"the parameter {name} is malformed",
        "errors": [{"detail": f"{name}: {problem}", "parameter": name}],
    }


def test_the_relation_route_is_described_with_its_parameters_and_response_model(
    client: TestClient,
) -> None:
    document = client.get("/openapi.json").json()

    operation = document["paths"]["/api/relations/{code}/versions"]["get"]
    assert operation["description"]
    assert operation["responses"]["200"]["content"] == {
        "application/json": {"schema": {"$ref": "#/components/schemas/RelationVersions"}}
    }
    parameters = {parameter["name"]: parameter for parameter in operation["parameters"]}
    assert {
        name: (parameter["in"], parameter["required"], parameter["schema"].get("type"))
        for name, parameter in parameters.items()
    } == {
        "code": ("path", True, "string"),
        "entity": ("query", False, "integer"),
        "as_of": ("query", False, "string"),
        "tz": ("query", False, "string"),
        "cursor": ("query", False, "string"),
        "limit": ("query", False, "integer"),
    }
    assert operation["parameters"][0]["name"] == "code"
    assert all(parameter["description"] for parameter in parameters.values())
    version = document["components"]["schemas"]["RelationVersion"]
    assert set(version["properties"]) == {"dataset", "period", "entities", "columns"}
    assert all(field["description"] for field in version["properties"].values())
