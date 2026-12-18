"""Where an entity's values come from, over HTTP: an API caller reads an entity's claims and every
dataset's attribute versions, each marked with whether readers see it at an as-of instant.

The marks are those of the read model behind `combupy show` (`combupy.entity_facts`) at the same
instant. The story is site S, which two datasets state: test.sample (priority 10) claims it from
2015-03-01 and changes its capacity from 100 to 130 MW on 2020-07-01, and test.other
(priority 100) claims it from 2014-06-01, with a capacity of 95 MW. So readers see test.other's
capacity until test.sample's starts. Plain dates are local days in America/Santiago, the demo
project's TIME_ZONE.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import pytest
from starlette.testclient import TestClient

from combupy.entity_facts import DatasetVersion, entity_facts
from combupy.query import entities
from tests.support import run

pytestmark = pytest.mark.usefixtures("project_data")


def read(client: TestClient, path: str, **parameters: str) -> list[dict[str, Any]]:
    """The results the API answers for `path`, with `parameters`, on their one page."""
    response = client.get(path, params=parameters)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/json"
    body = response.json()
    assert body["next"] is None
    results: list[dict[str, Any]] = body["results"]
    return results


def site_s() -> int:
    """Site S's id."""
    return entities("site").get(key="cl.site.s").id


def marks(results: list[dict[str, Any]]) -> list[tuple[str, bool]]:
    """Each version's dataset, and whether readers see it, as the API answers them."""
    return [(version["dataset"], version["seen"]) for version in results]


def read_marks(versions: Sequence[DatasetVersion[Any]]) -> list[tuple[str, bool]]:
    """Each version's dataset, and whether readers see it, as the Python API reads them."""
    return [(stated.dataset.key, stated.seen) for stated in versions]


def test_an_entity_s_claims_are_listed_with_the_one_that_names_it_marked(
    client: TestClient,
) -> None:
    claims = read(client, f"/api/entities/{site_s()}/claims", as_of="2019-01-01")

    assert claims == [
        {
            "dataset": "test.sample",
            "priority": 10,
            "seen": True,
            "key": "cl.site.s",
            "type": "site",
            "name": "Site S",
            "valid": {"from": "2015-03-01T00:00:00-03:00", "to": None},
        },
        {
            "dataset": "test.other",
            "priority": 100,
            "seen": False,
            "key": "cl.site.s",
            "type": "site",
            "name": "S solar park",
            "valid": {"from": "2014-06-01T00:00:00-04:00", "to": None},
        },
    ]
    for instant in ("2015-01-01", "2019-01-01"):
        answered = read(client, f"/api/entities/{site_s()}/claims", as_of=instant)
        assert marks(answered) == read_marks(entity_facts(site_s(), instant).claims)


def test_every_dataset_s_attribute_versions_are_listed_with_the_ones_readers_see_marked(
    client: TestClient,
) -> None:
    path = f"/api/entities/{site_s()}/attribute-versions"
    before = read(client, path, as_of="2015-01-01")
    between = read(client, path, as_of="2019-01-01")
    after = read(client, path, as_of="2020-07-01")

    def capacities(results: list[dict[str, Any]]) -> list[tuple[str, str, bool]]:
        return [
            (version["dataset"], version["attributes"]["capacity_mw"], version["seen"])
            for version in results
        ]

    assert capacities(before) == [
        ("test.other", "95", True),
        ("test.sample", "100", False),
        ("test.sample", "130", False),
    ]
    assert capacities(between) == [
        ("test.other", "95", False),
        ("test.sample", "100", True),
        ("test.sample", "130", False),
    ]
    assert capacities(after) == [
        ("test.other", "95", False),
        ("test.sample", "100", False),
        ("test.sample", "130", True),
    ]
    assert between[1] == {
        "dataset": "test.sample",
        "priority": 10,
        "seen": True,
        "key": "cl.site.s",
        "type": "site",
        "attributes": {"capacity_mw": "100", "status": "operating"},
        "valid": {"from": "2015-03-01T00:00:00-03:00", "to": "2020-07-01T00:00:00-04:00"},
    }
    for answered, instant in [
        (before, "2015-01-01"),
        (between, "2019-01-01"),
        (after, "2020-07-01"),
    ]:
        assert marks(answered) == read_marks(entity_facts(site_s(), instant).attributes)


@pytest.mark.parametrize("facts", ["claims", "attribute-versions"])
def test_before_an_entity_exists_readers_see_none_of_its_claims_and_versions(
    client: TestClient, facts: str
) -> None:
    results = read(client, f"/api/entities/{site_s()}/{facts}", as_of="2014-01-01")

    assert [version["dataset"] for version in results] == (
        ["test.sample", "test.other"]
        if facts == "claims"
        else ["test.other", "test.sample", "test.sample"]
    )
    assert [version["seen"] for version in results] == [False] * len(results)


@pytest.mark.parametrize("id", ["999999", str(2**63)])  # The second, beyond a bigint.
@pytest.mark.parametrize("facts", ["claims", "attribute-versions"])
def test_an_unknown_entity_id_is_not_found(client: TestClient, facts: str, id: str) -> None:
    response = client.get(f"/api/entities/{id}/{facts}")

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json() == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
        "detail": f"there is no entity {id}",
        "errors": [{"detail": f"there is no entity {id}"}],
    }


@pytest.mark.parametrize("facts", ["claims", "attribute-versions"])
def test_an_id_that_is_not_a_whole_number_is_malformed(client: TestClient, facts: str) -> None:
    response = client.get(f"/api/entities/s/{facts}")

    assert response.status_code == 400
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["errors"] == [
        {"detail": "id: 's' is not an entity id, which is a whole number", "parameter": "id"}
    ]


def test_tz_reads_a_plain_date_as_of_and_writes_validity_periods_in_its_zone(
    client: TestClient,
) -> None:
    """2020-07-01 starts at 04:00 UTC in Santiago, when test.sample's capacity of 130 MW starts,
    so at midnight UTC readers still see 100 MW."""
    path = f"/api/entities/{site_s()}/attribute-versions"
    in_santiago = read(client, path, as_of="2020-07-01")
    in_utc = read(client, path, as_of="2020-07-01", tz="UTC")

    assert [version["seen"] for version in in_santiago] == [False, False, True]
    assert [version["seen"] for version in in_utc] == [False, True, False]
    assert [version["valid"] for version in in_utc] == [
        {"from": "2014-06-01T04:00:00+00:00", "to": None},
        {"from": "2015-03-01T03:00:00+00:00", "to": "2020-07-01T04:00:00+00:00"},
        {"from": "2020-07-01T04:00:00+00:00", "to": None},
    ]
    assert marks(in_utc) == read_marks(
        entity_facts(site_s(), "2020-07-01T00:00:00+00:00").attributes
    )


def test_an_entity_has_attribute_versions_for_each_type_of_its_lineage(
    client: TestClient,
) -> None:
    """Region Ñuble's area is an administrative area's attribute, which its region type
    inherits."""
    nuble = entities("region").get(key="cl.region.nuble")

    versions = read(client, f"/api/entities/{nuble.id}/attribute-versions", as_of="2019-01-01")

    assert versions == [
        {
            "dataset": "test.sample",
            "priority": 10,
            "seen": True,
            "key": "cl.region.nuble",
            "type": "admin_area",
            "attributes": {"area_km2": "13089.22"},
            "valid": {"from": "2018-09-06T00:00:00-03:00", "to": None},
        }
    ]


def test_attribute_values_are_written_as_an_entity_s_attributes_are(client: TestClient) -> None:
    """Machine m2 is held in reserve from 2021, backing up machine m1: a numeric value reads as a
    string, a reference as the key of the entity it names, a code as its code, and a date as an
    ISO date. A version leaves out the attributes it gives no value, which are null."""
    m2 = entities("machine").as_of("2022-01-01").get(key="cl.machine.m2")

    versions = read(client, f"/api/entities/{m2.id}/attribute-versions", as_of="2022-01-01")

    assert [(version["seen"], version["attributes"]) for version in versions] == [
        (
            False,
            {
                "capacity_mw": "50",
                "status": "operating",
                "commissioned": "2009-12-15",
                "technology": "hydro",
            },
        ),
        (
            True,
            {
                "capacity_mw": "50",
                "status": "reserve",
                "commissioned": "2009-12-15",
                "technology": "hydro",
                "backs_up": "cl.machine.m1",
            },
        ),
    ]
    seen = client.get(f"/api/entities/{m2.id}", params={"as_of": "2022-01-01"}).json()
    assert {
        name: value for name, value in seen["attributes"].items() if value is not None
    } == versions[1]["attributes"]


def test_the_api_answers_the_claims_and_attribute_versions_combupy_show_prints(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code, out, err = run(["show", "cl.site.s", "--as-of", "2019-01-01", "--json"], capsys)
    assert (exit_code, err) == (0, "")
    shown = json.loads(out)

    claims = read(client, f"/api/entities/{site_s()}/claims", as_of="2019-01-01")
    versions = read(client, f"/api/entities/{site_s()}/attribute-versions", as_of="2019-01-01")

    assert claims == shown["claims"]
    assert versions == shown["attributes"]


def test_the_routes_are_in_the_openapi_document_with_their_parameters_and_response_models(
    client: TestClient,
) -> None:
    document = client.get("/openapi.json").json()
    schemas = document["components"]["schemas"]

    for path, model, item in [
        ("/api/entities/{id}/claims", "Claims", "Claim"),
        ("/api/entities/{id}/attribute-versions", "AttributeVersions", "AttributeVersion"),
    ]:
        assert set(document["paths"][path]) == {"get"}
        operation = document["paths"][path]["get"]
        assert operation["description"]
        assert [(p["name"], p["in"], p["required"]) for p in operation["parameters"]] == [
            ("id", "path", True),
            ("tz", "query", False),
            ("as_of", "query", False),
        ]
        assert operation["responses"]["200"]["content"] == {
            "application/json": {"schema": {"$ref": f"#/components/schemas/{model}"}}
        }
        assert set(schemas[model]["properties"]) == {"results", "next"}
        assert schemas[model]["properties"]["results"]["items"] == {
            "$ref": f"#/components/schemas/{item}"
        }
    assert set(schemas["Claim"]["properties"]) == {
        "dataset",
        "priority",
        "seen",
        "key",
        "type",
        "name",
        "valid",
    }
    assert set(schemas["AttributeVersion"]["properties"]) == {
        "dataset",
        "priority",
        "seen",
        "key",
        "type",
        "attributes",
        "valid",
    }
