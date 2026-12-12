"""Declaring the catalog: entity types as classes, checked when combupy loads the models."""

from __future__ import annotations

import pytest

import combupy
from combupy.catalog import CatalogError
from combupy.cli import main
from tests.support import Project

BASE = """
    from combupy import models


    class AdminArea(models.EntityType):
        class Meta:
            code = "admin_area"
            name = "Administrative area"
            abstract = True
"""

MISTAKES = """
    from combupy import models
    from demo import base


    class Region(base.AdminArea):
        class Meta:
            code = "region"
            name = "Region"


    class Province(models.EntityType):
        class Meta:
            code = "region"
            name = "Province"
"""


@pytest.fixture
def mistaken_catalog(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    """A catalog whose region's parent type is declared in a module MODELS doesn't list, and
    whose province reuses the region's code."""
    project.write("demo/__init__.py", "")
    project.write("demo/base.py", BASE)
    project.write("demo/models.py", MISTAKES)
    monkeypatch.setenv("COMBUPY_MODELS", "demo.models")


@pytest.mark.usefixtures("mistaken_catalog")
def test_catalog_mistakes_are_reported_together_when_the_models_load() -> None:
    with pytest.raises(CatalogError) as error:
        combupy.setup()

    assert error.value.problems == [
        "demo.models.Region: its parent type admin_area is not in the catalog"
        " (demo.base, which declares it, is not in MODELS)",
        "the entity type code region is declared twice: demo.models.Region and"
        " demo.models.Province",
    ]


@pytest.mark.usefixtures("mistaken_catalog")
def test_commands_stop_on_catalog_mistakes(capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = main(["makemigrations"])

    assert exit_code == 2
    assert capsys.readouterr().err == (
        "combupy: error: the catalog has 2 mistakes:\n"
        "  demo.models.Region: its parent type admin_area is not in the catalog"
        " (demo.base, which declares it, is not in MODELS)\n"
        "  the entity type code region is declared twice: demo.models.Region and"
        " demo.models.Province\n"
    )


def test_an_entity_type_needs_a_code_and_at_most_one_parent_type(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    project.write(
        "demo.py",
        """
        from combupy import models


        class Facility(models.EntityType):
            class Meta:
                code = "facility"


        class Site(Facility):
            class Meta:
                name = "Site"


        class Machine(models.EntityType):
            class Meta:
                code = "machine"


        class Hybrid(Facility, Machine):
            class Meta:
                code = "hybrid"
        """,
    )
    monkeypatch.setenv("COMBUPY_MODELS", "demo")

    with pytest.raises(CatalogError) as error:
        combupy.setup()

    assert error.value.problems == [
        "demo.Site: its Meta has no code",
        "demo.Hybrid: an entity type has one parent type, but it subclasses demo.Facility and"
        " demo.Machine",
    ]
