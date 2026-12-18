"""Hierarchies over HTTP: an API caller reads an entity's ancestors (or its nearest ancestor of an
entity type) and descendants, and a hierarchy's tree, as of an instant, on the test project's
registry.

Each answer is the Python API's hierarchy read at the same instant. The story is Ñuble's split out
of Biobío on 2018-09-06 (a local day in America/Santiago, the demo project's TIME_ZONE): the
commune of Chillán, and the sites S and T in it, moved that day from the old Ñuble province of
Biobío to the new Diguillín province of the Ñuble region. test.other places site S in Pinto from
then on, but ranks lower than test.sample, which keeps it in Chillán.
"""

from __future__ import annotations

from typing import Any

import pytest
from starlette.testclient import TestClient

from combupy.hierarchies import Ancestor, TreeNode
from combupy.models import EntityType
from combupy.query import entities
from tests.testproject.models import GeoAdmin

pytestmark = pytest.mark.usefixtures("project_data")

BEFORE_THE_SPLIT = "2017-06-01"
AFTER_THE_SPLIT = "2019-01-01"

BEYOND = str(2**63)
"""An entity id beyond those a bigint, and so the database, holds."""


def id_of(code: str, key: str) -> int:
    """The numeric id of the entity `key`, of the entity type `code`, which exists now."""
    return entities(code).get(key=key).id


def brief(entity: EntityType) -> dict[str, Any]:
    """An entity read through the Python API, as the hierarchy routes answer it."""
    return {
        "id": entity.id,
        "key": entity.key,
        "type": type(entity)._meta.code,
        "name": entity.name,
    }


def ancestor_json(ancestor: Ancestor) -> dict[str, Any]:
    return {**brief(ancestor.entity), "depth": ancestor.depth}


def node_json(node: TreeNode) -> dict[str, Any]:
    return {**brief(node.entity), "depth": node.depth, "path": [e.id for e in node.path]}


def results(response: Any) -> list[dict[str, Any]]:
    """The results of a one-page answer."""
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/json"
    body = response.json()
    assert body["next"] is None
    found: list[dict[str, Any]] = body["results"]
    return found


def keys_and_depths(found: list[dict[str, Any]]) -> list[tuple[str, int]]:
    return [(entity["key"], entity["depth"]) for entity in found]


def test_an_entity_s_ancestors_run_up_from_its_parent_as_of_the_instant(
    client: TestClient,
) -> None:
    site_s = id_of("site", "cl.site.s")
    path = f"/api/entities/{site_s}/ancestors"

    before = results(client.get(path, params={"hierarchy": "geo_admin", "as_of": BEFORE_THE_SPLIT}))
    after = results(client.get(path, params={"hierarchy": "geo_admin", "as_of": AFTER_THE_SPLIT}))

    assert keys_and_depths(before) == [
        ("cl.commune.chillan", 1),
        ("cl.province.nuble", 2),
        ("cl.region.biobio", 3),
        ("cl", 4),
    ]
    assert keys_and_depths(after) == [
        ("cl.commune.chillan", 1),
        ("cl.province.diguillin", 2),
        ("cl.region.nuble", 3),
        ("cl", 4),
    ]
    assert after[0] == {
        "id": id_of("commune", "cl.commune.chillan"),
        "key": "cl.commune.chillan",
        "type": "commune",
        "name": "Chillán",
        "depth": 1,
    }
    for answer, instant in [(before, BEFORE_THE_SPLIT), (after, AFTER_THE_SPLIT)]:
        read = GeoAdmin.objects.as_of(instant).ancestors("cl.site.s")
        assert answer == [ancestor_json(ancestor) for ancestor in read]


def test_an_entity_s_nearest_ancestor_of_an_entity_type_whatever_its_depth(
    client: TestClient,
) -> None:
    path = f"/api/entities/{id_of('site', 'cl.site.s')}/ancestors"

    def nearest(entity_type: str, instant: str) -> list[dict[str, Any]]:
        parameters = {"hierarchy": "geo_admin", "entity_type": entity_type, "as_of": instant}
        return results(client.get(path, params=parameters))

    region_before = nearest("region", BEFORE_THE_SPLIT)
    region_after = nearest("region", AFTER_THE_SPLIT)
    admin_area = nearest("admin_area", AFTER_THE_SPLIT)
    site = nearest("site", AFTER_THE_SPLIT)

    assert keys_and_depths(region_before) == [("cl.region.biobio", 3)]
    assert keys_and_depths(region_after) == [("cl.region.nuble", 3)]
    assert [(area["type"], area["key"], area["depth"]) for area in admin_area] == [
        ("commune", "cl.commune.chillan", 1)
    ]
    assert site == []
    for answer, entity_type, instant in [
        (region_before, "region", BEFORE_THE_SPLIT),
        (region_after, "region", AFTER_THE_SPLIT),
        (admin_area, "admin_area", AFTER_THE_SPLIT),
    ]:
        read = GeoAdmin.objects.as_of(instant).ancestor("cl.site.s", entity_type)
        assert read is not None
        [found] = answer
        assert found.items() >= brief(read).items()


def test_an_entity_s_descendants_as_of_the_instant_with_their_depths_and_paths_from_it(
    client: TestClient,
) -> None:
    def under(code: str, key: str, instant: str) -> list[dict[str, Any]]:
        path = f"/api/entities/{id_of(code, key)}/descendants"
        return results(client.get(path, params={"hierarchy": "geo_admin", "as_of": instant}))

    under_nuble = under("region", "cl.region.nuble", AFTER_THE_SPLIT)
    under_biobio_before = under("region", "cl.region.biobio", BEFORE_THE_SPLIT)
    under_biobio_after = under("region", "cl.region.biobio", AFTER_THE_SPLIT)

    assert keys_and_depths(under_nuble) == [
        ("cl.province.diguillin", 1),
        ("cl.commune.chillan", 2),
        ("cl.site.s", 3),
        ("cl.site.t", 3),
        ("cl.commune.pinto", 2),
    ]
    assert under_nuble[2] == {
        "id": id_of("site", "cl.site.s"),
        "key": "cl.site.s",
        "type": "site",
        "name": "Site S",
        "depth": 3,
        "path": [
            id_of("region", "cl.region.nuble"),
            id_of("province", "cl.province.diguillin"),
            id_of("commune", "cl.commune.chillan"),
            id_of("site", "cl.site.s"),
        ],
    }
    assert keys_and_depths(under_biobio_before) == [
        ("cl.province.nuble", 1),
        ("cl.commune.chillan", 2),
        ("cl.site.s", 3),
    ]
    assert under_biobio_after == []
    for answer, key, instant in [
        (under_nuble, "cl.region.nuble", AFTER_THE_SPLIT),
        (under_biobio_before, "cl.region.biobio", BEFORE_THE_SPLIT),
    ]:
        read = GeoAdmin.objects.as_of(instant).descendants(key)
        assert answer == [node_json(node) for node in read]


def test_a_hierarchy_s_tree_from_its_roots_as_of_the_instant(client: TestClient) -> None:
    def tree(instant: str) -> list[dict[str, Any]]:
        return results(client.get("/api/hierarchies/geo_admin/tree", params={"as_of": instant}))

    before = tree(BEFORE_THE_SPLIT)
    after = tree(AFTER_THE_SPLIT)

    assert keys_and_depths(before) == [
        ("cl", 0),
        ("cl.region.biobio", 1),
        ("cl.province.nuble", 2),
        ("cl.commune.chillan", 3),
        ("cl.site.s", 4),
    ]
    assert keys_and_depths(after) == [
        ("cl", 0),
        ("cl.region.biobio", 1),
        ("cl.region.nuble", 1),
        ("cl.province.diguillin", 2),
        ("cl.commune.chillan", 3),
        ("cl.site.s", 4),
        ("cl.site.t", 4),
        ("cl.commune.pinto", 3),
    ]
    assert after[0] == {
        "id": id_of("country", "cl"),
        "key": "cl",
        "type": "country",
        "name": "Chile",
        "depth": 0,
        "path": [id_of("country", "cl")],
    }
    for answer, instant in [(before, BEFORE_THE_SPLIT), (after, AFTER_THE_SPLIT)]:
        read = GeoAdmin.objects.as_of(instant).tree()
        assert answer == [node_json(node) for node in read]


def test_a_hierarchy_s_tree_from_an_entity_holds_it_and_everything_under_it(
    client: TestClient,
) -> None:
    nuble = id_of("region", "cl.region.nuble")
    chillan = id_of("commune", "cl.commune.chillan")

    def tree(entity: int, instant: str) -> list[dict[str, Any]]:
        parameters = {"entity": str(entity), "as_of": instant}
        return results(client.get("/api/hierarchies/geo_admin/tree", params=parameters))

    from_nuble = tree(nuble, AFTER_THE_SPLIT)
    from_chillan_before = tree(chillan, BEFORE_THE_SPLIT)
    from_nuble_before_it_existed = tree(nuble, BEFORE_THE_SPLIT)

    assert keys_and_depths(from_nuble) == [
        ("cl.region.nuble", 0),
        ("cl.province.diguillin", 1),
        ("cl.commune.chillan", 2),
        ("cl.site.s", 3),
        ("cl.site.t", 3),
        ("cl.commune.pinto", 2),
    ]
    assert from_nuble[0]["path"] == [nuble]
    assert keys_and_depths(from_chillan_before) == [("cl.commune.chillan", 0), ("cl.site.s", 1)]
    assert from_nuble_before_it_existed == []
    for answer, key, instant in [
        (from_nuble, "cl.region.nuble", AFTER_THE_SPLIT),
        (from_chillan_before, "cl.commune.chillan", BEFORE_THE_SPLIT),
    ]:
        read = GeoAdmin.objects.as_of(instant).tree(key)
        assert answer == [node_json(node) for node in read]


def problem_of(response: Any) -> dict[str, Any]:
    """The problem body of an error response."""
    assert response.headers["content-type"] == "application/problem+json"
    body: dict[str, Any] = response.json()
    assert body["status"] == response.status_code
    return body


@pytest.mark.parametrize(
    ("path", "parameters", "detail"),
    [
        ("/api/entities/999999/ancestors", {"hierarchy": "geo_admin"}, "there is no entity 999999"),
        (
            "/api/entities/999999/ancestors",
            {"hierarchy": "geo_admin", "entity_type": "region"},
            "there is no entity 999999",
        ),
        (
            "/api/entities/999999/descendants",
            {"hierarchy": "geo_admin"},
            "there is no entity 999999",
        ),
        ("/api/hierarchies/geo_admin/tree", {"entity": "999999"}, "there is no entity 999999"),
        # An id beyond a bigint names no entity either.
        (
            f"/api/entities/{BEYOND}/ancestors",
            {"hierarchy": "geo_admin"},
            f"there is no entity {BEYOND}",
        ),
        (
            f"/api/entities/{BEYOND}/ancestors",
            {"hierarchy": "geo_admin", "entity_type": "region"},
            f"there is no entity {BEYOND}",
        ),
        (
            f"/api/entities/{BEYOND}/descendants",
            {"hierarchy": "geo_admin"},
            f"there is no entity {BEYOND}",
        ),
        ("/api/hierarchies/geo_admin/tree", {"entity": BEYOND}, f"there is no entity {BEYOND}"),
        (
            "/api/entities/{site_s}/ancestors",
            {"hierarchy": "planets"},
            "there is no hierarchy planets",
        ),
        (
            "/api/entities/{site_s}/descendants",
            {"hierarchy": "planets"},
            "there is no hierarchy planets",
        ),
        ("/api/hierarchies/planets/tree", {}, "there is no hierarchy planets"),
        (
            "/api/entities/{site_s}/ancestors",
            {"hierarchy": "geo_admin", "entity_type": "planet"},
            "there is no entity type planet",
        ),
    ],
)
def test_an_unknown_entity_id_hierarchy_or_entity_type_is_not_found(
    client: TestClient, path: str, parameters: dict[str, str], detail: str
) -> None:
    site_s = id_of("site", "cl.site.s")

    response = client.get(path.format(site_s=site_s), params=parameters)

    assert response.status_code == 404
    problem = problem_of(response)
    assert (problem["detail"], problem["errors"]) == (detail, [{"detail": detail}])


@pytest.mark.parametrize(
    ("path", "parameters", "name", "detail"),
    [
        (
            "/api/hierarchies/geo_admin/tree",
            {"entity": "cl.site.s"},
            "entity",
            "entity: 'cl.site.s' is not an entity id, which is a whole number",
        ),
        (
            "/api/entities/cl.site.s/ancestors",
            {"hierarchy": "geo_admin"},
            "id",
            "id: 'cl.site.s' is not an entity id, which is a whole number",
        ),
    ],
)
def test_a_malformed_parameter_is_a_bad_request(
    client: TestClient, path: str, parameters: dict[str, str], name: str, detail: str
) -> None:
    site_s = id_of("site", "cl.site.s")

    response = client.get(path.format(site_s=site_s), params=parameters)

    assert response.status_code == 400
    problem = problem_of(response)
    assert problem["detail"] == f"the parameter {name} is malformed"
    assert problem["errors"] == [{"detail": detail, "parameter": name}]


@pytest.mark.parametrize("walk", ["ancestors", "descendants"])
def test_a_missing_hierarchy_is_a_bad_request_naming_it(client: TestClient, walk: str) -> None:
    site_s = id_of("site", "cl.site.s")

    alone = problem_of(client.get(f"/api/entities/{site_s}/{walk}"))
    beside_a_malformed_one = problem_of(
        client.get(f"/api/entities/{site_s}/{walk}", params={"tz": "Nowhere"})
    )

    missing = {
        "detail": "hierarchy: no value is given, and the route needs one",
        "parameter": "hierarchy",
    }
    assert (alone["status"], alone["detail"], alone["errors"]) == (
        400,
        "the parameter hierarchy is missing",
        [missing],
    )
    assert beside_a_malformed_one["detail"] == (
        "the parameter hierarchy is missing, and the parameter tz is malformed"
    )
    assert beside_a_malformed_one["errors"] == [
        {"detail": "tz: 'Nowhere' is not a known time zone", "parameter": "tz"},
        missing,
    ]


def test_the_hierarchy_routes_are_in_the_openapi_document_with_their_parameters_and_models(
    client: TestClient,
) -> None:
    document = client.get("/openapi.json").json()

    def parameters_of(path: str) -> list[tuple[str, str, bool, dict[str, Any]]]:
        operation = document["paths"][path]["get"]
        assert operation["description"]
        assert all(parameter["description"] for parameter in operation["parameters"])
        return [(p["name"], p["in"], p["required"], p["schema"]) for p in operation["parameters"]]

    def answer_of(path: str) -> str:
        content = document["paths"][path]["get"]["responses"]["200"]["content"]
        reference: str = content["application/json"]["schema"]["$ref"]
        return reference.removeprefix("#/components/schemas/")

    string, integer = {"type": "string"}, {"type": "integer"}
    assert parameters_of("/api/entities/{id}/ancestors") == [
        ("id", "path", True, integer),
        ("tz", "query", False, string),
        ("as_of", "query", False, string),
        ("hierarchy", "query", True, string),
        ("entity_type", "query", False, string),
    ]
    assert parameters_of("/api/entities/{id}/descendants") == [
        ("id", "path", True, integer),
        ("tz", "query", False, string),
        ("as_of", "query", False, string),
        ("hierarchy", "query", True, string),
    ]
    assert parameters_of("/api/hierarchies/{code}/tree") == [
        ("code", "path", True, string),
        ("tz", "query", False, string),
        ("as_of", "query", False, string),
        ("entity", "query", False, integer),
    ]
    schemas = document["components"]["schemas"]
    for path, page, item, fields in [
        ("/api/entities/{id}/ancestors", "Ancestors", "Ancestor", {"depth"}),
        ("/api/entities/{id}/descendants", "Descendants", "TreeNode", {"depth", "path"}),
        ("/api/hierarchies/{code}/tree", "Tree", "TreeNode", {"depth", "path"}),
    ]:
        assert answer_of(path) == page
        assert schemas[page]["properties"]["results"]["items"] == {
            "$ref": f"#/components/schemas/{item}"
        }
        assert set(schemas[item]["properties"]) == {"id", "key", "type", "name", *fields}
    assert schemas["TreeNode"]["properties"]["path"]["items"] == integer
