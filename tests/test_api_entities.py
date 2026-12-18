"""Entities over HTTP: an API caller lists the entities of an entity type as of an instant, finds
one by key, and fetches one by id, on the test project's registry.

Each answer is the Python API's at the same instant: the entities of the type and its subtypes
that exist then, each with its resolved name and the attributes in force from the dataset with
the lowest priority number. Plain dates are local days in America/Santiago, the demo project's
TIME_ZONE. The story is site S, whose capacity test.sample changes from 100 to 130 MW on
2020-07-01, and machine m2, which ends on 2024-07-01.
"""

from __future__ import annotations

import math
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from starlette.testclient import TestClient

from combupy.models import EntityType
from combupy.query import entities
from combupy.registry import current
from combupy.sync import AttributeVersion, Claim, Dataset, DesiredState, sync
from tests.testproject.models import Machine

pytestmark = pytest.mark.usefixtures("project_data")


def as_json(entity: EntityType, time_zone: str = "America/Santiago") -> dict[str, Any]:
    """An entity read through the Python API, as the HTTP API answers it."""

    def value(value: object) -> object:
        if isinstance(value, Decimal):
            return str(value)
        if isinstance(value, datetime):
            return value.astimezone(ZoneInfo(time_zone)).isoformat()
        if isinstance(value, date):
            return value.isoformat()
        return value

    code = type(entity)._meta.code
    assert code is not None
    return {
        "id": entity.id,
        "key": entity.key,
        "type": code,
        "name": entity.name,
        "lifetime": {"from": value(entity.lifetime.start), "to": value(entity.lifetime.end)},
        "attributes": {
            name: value(getattr(entity, name)) for name in current().catalog.attributes(code)
        },
    }


def listed(client: TestClient, code: str, **parameters: str) -> list[dict[str, Any]]:
    """The entities of the type `code` that the API lists, with `parameters`, on one page."""
    response = client.get(f"/api/entity-types/{code}/entities", params=parameters)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/json"
    body = response.json()
    assert body["next"] is None
    results: list[dict[str, Any]] = body["results"]
    return results


def test_a_type_s_entities_are_listed_with_the_attributes_in_force_at_the_instant(
    client: TestClient,
) -> None:
    before = listed(client, "site", as_of="2020-06-30")
    after = listed(client, "site", as_of="2020-07-01")

    site_s = next(site for site in before if site["key"] == "cl.site.s")
    assert site_s == {
        "id": site_s["id"],
        "key": "cl.site.s",
        "type": "site",
        "name": "Site S",
        "lifetime": {"from": "2014-06-01T00:00:00-04:00", "to": None},
        "attributes": {"capacity_mw": "100", "status": "operating"},
    }
    assert {site["key"]: site["attributes"]["capacity_mw"] for site in before} == {
        "cl.site.s": "100",
        "cl.site.t": "20",
    }
    assert {site["key"]: site["attributes"]["capacity_mw"] for site in after} == {
        "cl.site.s": "130",
        "cl.site.t": "20",
    }
    for answer, instant in [(before, "2020-06-30"), (after, "2020-07-01")]:
        read = sorted(entities("site").as_of(instant), key=lambda site: site.id)
        assert answer == [as_json(site) for site in read]


def test_an_abstract_type_lists_its_subtypes_entities_each_with_its_own_attributes(
    client: TestClient,
) -> None:
    facilities = listed(client, "facility", as_of="2020-06-30")

    assert sorted((facility["type"], facility["key"]) for facility in facilities) == [
        ("machine", "cl.machine.m1"),
        ("machine", "cl.machine.m2"),
        ("site", "cl.site.s"),
        ("site", "cl.site.t"),
    ]
    m2 = next(facility for facility in facilities if facility["key"] == "cl.machine.m2")
    assert m2["lifetime"] == {
        "from": "2010-01-01T00:00:00-03:00",
        "to": "2024-07-01T00:00:00-04:00",
    }
    assert m2["attributes"] == {
        "capacity_mw": "50",
        "status": "operating",
        "units": None,
        "efficiency": None,
        "hybrid": None,
        "commissioned": "2009-12-15",
        "inspected": None,
        "technology": "hydro",
        "backs_up": None,
    }
    read = sorted(entities("facility").as_of("2020-06-30"), key=lambda facility: facility.id)
    assert facilities == [as_json(facility) for facility in read]


def test_a_key_finds_an_entity_s_id_among_a_type_s_entities(client: TestClient) -> None:
    [site_s] = listed(client, "site", key="cl.site.s")
    found_as_facility = listed(client, "facility", key="cl.site.s")
    not_a_region = listed(client, "region", key="cl.site.s")

    assert site_s["key"] == "cl.site.s"
    assert site_s["id"] == entities("site").get(key="cl.site.s").id
    assert found_as_facility == [site_s]
    assert not_a_region == []


def test_one_entity_is_fetched_by_id_as_of_an_instant(client: TestClient) -> None:
    site_s = entities("site").get(key="cl.site.s")

    before = client.get(f"/api/entities/{site_s.id}", params={"as_of": "2020-06-30"})
    after = client.get(f"/api/entities/{site_s.id}", params={"as_of": "2020-07-01"})

    assert before.status_code == 200
    assert before.headers["content-type"] == "application/json"
    assert before.json() == {
        "id": site_s.id,
        "key": "cl.site.s",
        "type": "site",
        "name": "Site S",
        "lifetime": {"from": "2014-06-01T00:00:00-04:00", "to": None},
        "attributes": {"capacity_mw": "100", "status": "operating"},
    }
    assert after.json()["attributes"] == {"capacity_mw": "130", "status": "operating"}
    for answer, instant in [(before, "2020-06-30"), (after, "2020-07-01")]:
        assert answer.json() == as_json(entities("site").as_of(instant).get(id=site_s.id))


def problem_of(response: Any) -> dict[str, Any]:
    """The problem body of an error response."""
    assert response.headers["content-type"] == "application/problem+json"
    body: dict[str, Any] = response.json()
    assert body["status"] == response.status_code
    assert body["errors"] == [{"detail": body["detail"]}] or len(body["errors"]) > 1
    return body


def test_an_entity_that_does_not_exist_at_the_instant_is_not_found(client: TestClient) -> None:
    m2 = entities("machine").as_of("2020-06-30").get(key="cl.machine.m2")

    response = client.get(f"/api/entities/{m2.id}", params={"as_of": "2024-07-01"})
    in_utc = client.get(f"/api/entities/{m2.id}", params={"as_of": "2024-07-02", "tz": "UTC"})

    assert response.status_code == 404
    # The instant is written in the request's time zone, as an answer's are: TIME_ZONE, or tz.
    assert problem_of(response)["detail"] == (
        f"no machine entity matches id={m2.id} as of 2024-07-01T00:00:00-04:00"
    )
    assert problem_of(in_utc)["detail"] == (
        f"no machine entity matches id={m2.id} as of 2024-07-02T00:00:00+00:00"
    )


@pytest.mark.parametrize("id", ["999999", str(2**63)])  # The second, beyond a bigint.
def test_an_unknown_entity_id_is_not_found(client: TestClient, id: str) -> None:
    response = client.get(f"/api/entities/{id}")

    assert response.status_code == 404
    assert problem_of(response)["detail"] == f"there is no entity {id}"


def test_an_unknown_entity_type_is_not_found(client: TestClient) -> None:
    response = client.get("/api/entity-types/plant/entities")

    assert response.status_code == 404
    assert problem_of(response)["detail"] == "there is no entity type plant"


def test_a_float_s_nan_and_infinities_are_written_as_strings(client: TestClient) -> None:
    """JSON has no NaN or infinity: they are the strings Python's `float` reads back."""
    floats = Dataset("test.floats", kind="source", priority=50)
    efficiencies = {"m.nan": math.nan, "m.inf": math.inf, "m.minus.inf": -math.inf}
    sync(
        DesiredState(
            floats,
            claims=[Claim(key, Machine, key) for key in efficiencies],
            attributes=[
                AttributeVersion(key, Machine, {"status": "testing", "efficiency": efficiency})
                for key, efficiency in efficiencies.items()
            ],
        )
    )

    machines = {
        machine["key"]: machine["attributes"]["efficiency"]
        for machine in listed(client, "machine")
        if machine["key"] in efficiencies
    }

    assert machines == {"m.nan": "NaN", "m.inf": "Infinity", "m.minus.inf": "-Infinity"}
