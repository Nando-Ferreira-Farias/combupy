"""The catalog over HTTP: an API caller lists the entity types, hierarchies and datasets of a
project made by `startproject`, served on the test project's registry.

Each list answers what the Python API gives: the catalog's entity types and hierarchies, and the
datasets in the registry with their priority.
"""

from __future__ import annotations

import dataclasses

import pytest
from starlette.testclient import TestClient

from combupy.datasets import datasets
from combupy.registry import Registry


def test_the_entity_types_are_listed_as_the_catalog_declares_them(
    client: TestClient, registry: Registry
) -> None:
    response = client.get("/api/entity-types")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    body = response.json()
    assert body == {
        "results": [
            {"code": info.code, "name": info.name, "parent": info.parent, "abstract": info.abstract}
            for info in registry.catalog.entity_types.values()
        ],
        "next": None,
    }
    assert {
        "code": "admin_area",
        "name": "Administrative area",
        "parent": None,
        "abstract": True,
    } in body["results"]
    assert {
        "code": "solar_park",
        "name": "Solar park",
        "parent": "site",
        "abstract": False,
    } in body["results"]


def test_the_hierarchies_are_listed_with_their_rules(
    client: TestClient, registry: Registry
) -> None:
    response = client.get("/api/hierarchies")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    body = response.json()
    assert body == {
        "results": [
            {
                "code": info.code,
                "name": info.name,
                "description": info.description,
                "rules": [{"parent": rule.parent, "child": rule.child} for rule in info.rules],
            }
            for info in registry.catalog.hierarchies.values()
        ],
        "next": None,
    }
    assert {
        "code": "site_composition",
        "name": "Site composition",
        "description": "",
        "rules": [
            {"parent": None, "child": "site"},
            {"parent": "site", "child": "site"},
            {"parent": "site", "child": "machine"},
            {"parent": "site", "child": "machine_group"},
            {"parent": "machine_group", "child": "machine"},
        ],
    } in body["results"]


@pytest.mark.usefixtures("project_data")
def test_the_datasets_are_listed_with_their_priority_in_the_order_they_win(
    client: TestClient,
) -> None:
    response = client.get("/api/datasets")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    body = response.json()
    assert body == {
        "results": [dataclasses.asdict(dataset) for dataset in datasets()],
        "next": None,
    }
    assert [(dataset["key"], dataset["priority"]) for dataset in body["results"]] == [
        ("cl.curated", 0),
        ("test.sample", 10),
        ("test.other", 100),
    ]
    assert body["results"][0] == {
        "key": "cl.curated",
        "kind": "curated",
        "priority": 0,
        "timezone": "America/Santiago",
        "description": "Hand-maintained registry data for Chile: what no source provides.",
    }
