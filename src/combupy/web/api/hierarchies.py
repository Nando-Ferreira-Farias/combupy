"""Hierarchies over HTTP: an entity's ancestors and descendants, and a hierarchy's tree, as of an
instant.

Each route answers as the Python API's hierarchy reads (`combupy.hierarchies`) at the as-of
instant, a hierarchy given by its code and an entity by its numeric id. Those reads give entities
without their attributes, so the routes answer each one briefly (`EntitySummary`), with its depth,
and a tree's node with its path. An answer is one page: its `next` is always null.
"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import WithJsonSchema
from starlette.requests import Request
from starlette.responses import Response

from combupy.hierarchies import Ancestor as AncestorRead
from combupy.hierarchies import TreeNode as TreeNodeRead
from combupy.hierarchies import hierarchy
from combupy.models import EntityType
from combupy.web.api.entities import EntityParameters, entity_id
from combupy.web.parameters import AsOfParameters, read_with
from combupy.web.problems import ProblemError
from combupy.web.responses import Page, ResponseModel, json_response


class EntitySummary(ResponseModel):
    """An entity in a hierarchy: its id, key, entity type and name, without its lifetime and
    attributes, which the read of one entity by its id gives."""

    id: int
    """The entity's numeric id, which never changes."""
    key: str
    """The entity's key: its permanent, human-readable identifier, unique in the registry, such
    as `cl.commune.chillan`."""
    type: str
    """The code of the entity's own entity type, such as `commune`."""
    name: str
    """The entity's name, as the claim of the dataset with the lowest priority number gives it."""


class Ancestor(EntitySummary):
    """An ancestor: an entity above another in a hierarchy at the as-of instant."""

    depth: int
    """How far above the entity it is: 1 for its parent, 2 for its grandparent, and so on. Ask
    for an ancestor by its entity type, never by its depth: inserting a level in the hierarchy
    changes depths."""

    @classmethod
    def of(cls, ancestor: AncestorRead) -> Ancestor:
        """The ancestor, as the Python API read it."""
        return cls(**_summary(ancestor.entity), depth=ancestor.depth)


class TreeNode(EntitySummary):
    """An entity in a hierarchy's tree at the as-of instant, with its place in the tree. The top
    of the tree is a root of the hierarchy, or the entity the tree is read from, such as the
    entity whose descendants are read."""

    depth: int
    """How far below the top of the tree it is: 0 at the top, 1 for the top's children, and so
    on."""
    path: list[int]
    """The ids of the entities from the top of the tree down to this one, both included."""

    @classmethod
    def of(cls, node: TreeNodeRead) -> TreeNode:
        """The node, as the Python API read it."""
        path = [entity.id for entity in node.path]
        return cls(**_summary(node.entity), depth=node.depth, path=path)


class Ancestors(Page[Ancestor]):
    """An entity's ancestors in a hierarchy at the as-of instant, nearest first, in one page."""


class EntityInHierarchyParameters(EntityParameters):
    """The parameters of a read of an entity in a hierarchy, such as its descendants."""

    hierarchy: str
    """The code of the hierarchy, such as `geo_admin`."""


class AncestorParameters(EntityInHierarchyParameters):
    """The parameters of a read of an entity's ancestors in a hierarchy."""

    entity_type: str | None = None
    """The code of an entity type, such as `region`: only the nearest ancestor of that type or a
    subtype of it, whatever its depth. Default: every ancestor."""


def list_ancestors(request: Request) -> Response:
    """An entity's ancestors in a hierarchy at the as-of instant, nearest first: its parent at
    depth 1, its grandparent at depth 2, and so on, up to depth 100. Empty when nothing places
    the entity under another then.

    Given an entity type, only the nearest ancestor of that type or a subtype of it, whatever its
    depth, or none. Ask for an ancestor by its type, never by its depth: inserting a level in the
    hierarchy changes depths, but not the answer. An unknown entity id, hierarchy or entity type
    is not found (404)."""
    parameters = AncestorParameters.from_request(request)
    try:
        read = hierarchy(parameters.hierarchy).as_of(parameters.as_of)
        found = read.ancestors(parameters.id)
        if parameters.entity_type is not None:
            nearest = read.ancestor(parameters.id, parameters.entity_type)
            found = [ancestor for ancestor in found if ancestor.entity == nearest]
    except LookupError as error:
        raise ProblemError(404, str(error)) from None
    page = Ancestors(results=[Ancestor.of(ancestor) for ancestor in found], next=None)
    return json_response(page, time_zone=parameters.time_zone)


class Descendants(Page[TreeNode]):
    """An entity's descendants in a hierarchy at the as-of instant, in the order of its tree, in
    one page."""


def list_descendants(request: Request) -> Response:
    """An entity's descendants in a hierarchy at the as-of instant: the entities under it, each
    before its children and siblings in the order of their keys, each with its depth below the
    entity (1 for its children) and its path from it. Empty when nothing is under the entity
    then.
    An unknown entity id or hierarchy is not found (404)."""
    parameters = EntityInHierarchyParameters.from_request(request)
    try:
        found = hierarchy(parameters.hierarchy).as_of(parameters.as_of).descendants(parameters.id)
    except LookupError as error:
        raise ProblemError(404, str(error)) from None
    page = Descendants(results=[TreeNode.of(node) for node in found], next=None)
    return json_response(page, time_zone=parameters.time_zone)


class Tree(Page[TreeNode]):
    """A hierarchy's tree at the as-of instant, each node before its children and siblings in the
    order of their keys, in one page."""


class TreeParameters(AsOfParameters):
    """The parameters of a read of a hierarchy's tree."""

    code: str
    """The code of the hierarchy, such as `geo_admin`."""
    entity: Annotated[int | None, read_with(entity_id), WithJsonSchema({"type": "integer"})] = None
    """The numeric id of the entity at the top of the tree. Default: the tree from the
    hierarchy's roots."""


def get_tree(request: Request) -> Response:
    """A hierarchy's tree at the as-of instant, from its roots, or from an entity down: each node
    before its children, siblings in the order of their keys, each with its depth and its path
    from the top of the tree. The tree from an entity holds the entity and everything under it,
    and is empty when nothing places the entity in the hierarchy then. An unknown hierarchy or
    entity id is not found (404)."""
    parameters = TreeParameters.from_request(request)
    try:
        found = hierarchy(parameters.code).as_of(parameters.as_of).tree(parameters.entity)
    except LookupError as error:
        raise ProblemError(404, str(error)) from None
    page = Tree(results=[TreeNode.of(node) for node in found], next=None)
    return json_response(page, time_zone=parameters.time_zone)


def _summary(entity: EntityType) -> dict[str, Any]:
    """The fields of `EntitySummary` for `entity`, as the Python API read it."""
    return {
        "id": entity.id,
        "key": entity.key,
        "type": type(entity)._meta.code,
        "name": entity.name,
    }
