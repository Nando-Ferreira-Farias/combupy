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

from collections.abc import Sequence
from typing import Any

import pytest
from starlette.testclient import TestClient

from combupy.entity_facts import DatasetVersion, entity_facts
from combupy.query import entities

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
