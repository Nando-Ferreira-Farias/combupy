"""The data contract: a dataset as a folder of TSV files, read into a desired state.

The folders here re-tell the Biobío/Ñuble 2018 split: the Ñuble region was created on 2018-09-06,
a local day in America/Santiago, which began at 03:00 UTC. Reading a folder needs the project's
catalog, never its database.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

import combupy
from combupy.catalog import CatalogError
from combupy.data_contract import DataContractError, FolderReading, Problem, header, read_folder
from combupy.registry import teardown
from combupy.sync import (
    Alias,
    AttributeVersion,
    Claim,
    Dataset,
    DesiredState,
    Edge,
    Plan,
    RelationVersion,
    sync,
)
from tests.support import Project
from tests.testproject.models import (
    AdminArea,
    Commune,
    Country,
    GeoAdmin,
    Machine,
    Province,
    Region,
    Site,
    SiteComposition,
    Supply,
)

DATA = Path(__file__).parent / "testproject" / "data"
"""The test project's dataset folders: the Biobío/Ñuble split, as cl.curated, test.sample and
test.other state it."""

SEPTEMBER_6_2018_IN_CHILE = datetime(2018, 9, 6, 3, tzinfo=UTC)
SPLIT = "2018-09-06"

CL_CURATED = DesiredState(
    Dataset(
        "cl.curated",
        kind="curated",
        timezone="America/Santiago",
        description="Hand-maintained registry data for Chile: what no source provides.",
    ),
    claims=[Claim("cl", Country, "Chile")],
    attributes=[
        AttributeVersion("cl", Country, {"currency": "CLP", "timezone": "America/Santiago"})
    ],
    edges=[Edge(GeoAdmin, "cl", None)],
    aliases=[Alias("cl", "iso3166.alpha2", "CL"), Alias("cl", "iso3166.alpha3", "CHL")],
)
"""What the folder cl.curated states, written in Python."""


def area(key: str, km2: str, start: str | None = None, end: str | None = None) -> AttributeVersion:
    return AttributeVersion(key, AdminArea, {"area_km2": km2}, start, end)


def site(key: str, mw: int, start: str, end: str | None = None) -> AttributeVersion:
    return AttributeVersion(key, Site, {"capacity_mw": mw, "status": "operating"}, start, end)


TEST_SAMPLE = DesiredState(
    Dataset(
        "test.sample",
        kind="curated",
        timezone="America/Santiago",
        description="Biobío and Ñuble around the 2018 split, and two sites with their machines.",
    ),
    claims=[
        Claim("cl.region.biobio", Region, "Biobío"),
        Claim("cl.region.nuble", Region, "Ñuble", start=SPLIT),
        Claim("cl.province.nuble", Province, "Ñuble", end=SPLIT),
        Claim("cl.province.diguillin", Province, "Diguillín", start=SPLIT),
        Claim("cl.commune.chillan", Commune, "Chillán"),
        Claim("cl.site.s", Site, "Site S", start="2015-03-01"),
        Claim("cl.site.t", Site, "Site T", start="2018-01-01"),
        Claim("cl.machine.m1", Machine, "Site S machine 1", start="2015-03-01"),
        Claim("cl.machine.m2", Machine, "Old machine", "2010-01-01", "2024-07-01"),
    ],
    attributes=[
        area("cl", "752842.93"),
        area("cl.region.biobio", "23990.58"),
        area("cl.region.nuble", "13089.22", start=SPLIT),
        area("cl.province.nuble", "13178", end=SPLIT),
        area("cl.province.diguillin", "5192.08", start=SPLIT),
        area("cl.commune.chillan", "477.18"),
        site("cl.site.s", 100, "2015-03-01", "2020-07-01"),
        site("cl.site.s", 130, "2020-07-01"),
        site("cl.site.t", 20, "2018-01-01"),
        AttributeVersion(
            "cl.machine.m1",
            Machine,
            {
                "capacity_mw": 100,
                "status": "operating",
                "technology": "solar",
                "commissioned": date(2015, 3, 1),
            },
            "2015-03-01",
        ),
        AttributeVersion(
            "cl.machine.m2",
            Machine,
            {
                "capacity_mw": 50,
                "status": "operating",
                "technology": "hydro",
                "commissioned": date(2009, 12, 15),
            },
            "2010-01-01",
            "2021-01-01",
        ),
        AttributeVersion(
            "cl.machine.m2",
            Machine,
            {
                "capacity_mw": 50,
                "status": "reserve",
                "technology": "hydro",
                "commissioned": date(2009, 12, 15),
                "backs_up": "cl.machine.m1",
            },
            "2021-01-01",
            "2024-07-01",
        ),
    ],
    edges=[
        Edge(GeoAdmin, "cl.region.biobio", "cl"),
        Edge(GeoAdmin, "cl.region.nuble", "cl", start=SPLIT),
        Edge(GeoAdmin, "cl.province.nuble", "cl.region.biobio", end=SPLIT),
        Edge(GeoAdmin, "cl.province.diguillin", "cl.region.nuble", start=SPLIT),
        Edge(GeoAdmin, "cl.commune.chillan", "cl.province.nuble", end=SPLIT),
        Edge(GeoAdmin, "cl.commune.chillan", "cl.province.diguillin", start=SPLIT),
        Edge(GeoAdmin, "cl.site.s", "cl.commune.chillan", start="2015-03-01"),
        Edge(GeoAdmin, "cl.site.t", "cl.commune.chillan", start="2018-01-01"),
        Edge(SiteComposition, "cl.site.s", None, start="2015-03-01"),
        Edge(SiteComposition, "cl.site.t", None, start="2018-01-01"),
        Edge(SiteComposition, "cl.machine.m1", "cl.site.s", start="2015-03-01"),
    ],
    relations=[
        RelationVersion(
            Supply, {"machine": "cl.machine.m1", "site": "cl.site.s"}, {"share": 1}, "2015-03-01"
        )
    ],
    aliases=[
        Alias("cl.commune.chillan", "cl.cut", "08401", end=SPLIT),
        Alias("cl.commune.chillan", "cl.cut", "16101", start=SPLIT),
    ],
)
"""What the folder test.sample states, written in Python."""

TEST_OTHER = DesiredState(
    Dataset(
        "test.other",
        kind="source",
        priority=100,
        timezone="America/Santiago",
        description="A second source, which disagrees with test.sample about site S.",
    ),
    claims=[
        Claim("cl.commune.pinto", Commune, "Pinto"),
        Claim("cl.site.s", Site, "S solar park", start="2014-06-01"),
    ],
    attributes=[site("cl.site.s", 95, "2014-06-01")],
    edges=[
        Edge(GeoAdmin, "cl.commune.pinto", "cl.province.diguillin", start=SPLIT),
        Edge(GeoAdmin, "cl.site.s", "cl.commune.pinto", start=SPLIT),
    ],
)
"""What the folder test.other states, written in Python."""


class Folder:
    """A dataset folder that a test writes TSV files into. In the rows a test writes, `|`
    separates the cells (a TAB in the file)."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def write(self, relative_path: str, *rows: str) -> Path:
        path = self.root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(row.replace("|", "\t") + "\n" for row in rows))
        return path


@pytest.fixture
def folder(project: Project, monkeypatch: pytest.MonkeyPatch) -> Folder:
    """The folder of test.sample, a curated dataset in America/Santiago, in a project whose
    catalog is the test project's, with no database configured."""
    monkeypatch.setenv("COMBUPY_MODELS", "tests.testproject.models")
    folder = Folder(project.root / "test.sample")
    folder.write(
        "_dataset.tsv",
        "field|value",
        "key|test.sample",
        "kind|curated",
        "timezone|America/Santiago",
    )
    return folder


def test_a_plain_date_is_the_local_midnight_of_the_datasets_time_zone(folder: Folder) -> None:
    folder.write(
        "entity/region.tsv",
        "key|name|exists_from|exists_to",
        "cl.region.nuble|Ñuble|2018-09-06|",
    )

    desired = read_folder(folder.root).desired_state()

    assert desired.dataset == Dataset("test.sample", kind="curated", timezone="America/Santiago")
    assert desired.claims == (
        Claim("cl.region.nuble", "region", "Ñuble", SEPTEMBER_6_2018_IN_CHILE, None),
    )


def test_without_a_time_zone_of_its_own_a_dataset_reads_plain_dates_in_time_zone(
    folder: Folder, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COMBUPY_TIME_ZONE", "America/Santiago")
    folder.write(
        "_dataset.tsv",
        "field|value",
        "key|test.other",
        "kind|source",
        "priority|-5",
        "description|A second source, which disagrees about Ñuble.",
    )
    folder.write(
        "entity/province.tsv",
        "key|name|exists_from|exists_to",
        "cl.province.nuble|Ñuble||2018-09-06",
        "cl.province.diguillin|Diguillín|2018-09-06T00:00:00-03:00|",
        "cl.province.punilla|Punilla|2018-09-06T03:00:00+00:00|2100-01-01T00:00",
    )

    desired = read_folder(folder.root).desired_state()

    assert desired.dataset == Dataset(
        "test.other",
        kind="source",
        priority=-5,
        description="A second source, which disagrees about Ñuble.",
    )
    assert desired.claims == (
        Claim("cl.province.nuble", "province", "Ñuble", None, SEPTEMBER_6_2018_IN_CHILE),
        Claim("cl.province.diguillin", "province", "Diguillín", SEPTEMBER_6_2018_IN_CHILE, None),
        Claim(
            "cl.province.punilla",
            "province",
            "Punilla",
            SEPTEMBER_6_2018_IN_CHILE,
            datetime(2100, 1, 1, 3, tzinfo=UTC),
        ),
    )


def test_an_attribute_file_holds_versions_of_its_entity_types_own_attributes(
    folder: Folder,
) -> None:
    folder.write(
        "attribute/admin_area.tsv",
        "key|valid_from|valid_to|area_km2",
        "cl.region.nuble|2018-09-06||13089.22",
        "cl.commune.chillan|||",
    )
    folder.write(
        "attribute/machine.tsv",
        "key|valid_from|valid_to|status|units|hybrid|commissioned|inspected|technology|backs_up",
        "cl.machine.m2|2021-01-01|2024-07-01|reserve|2|false|2010-01-01|2023-05-02T10:30|hydro"
        "|cl.machine.m1",
    )

    desired = read_folder(folder.root).desired_state()

    assert desired.attributes == (
        AttributeVersion(
            "cl.region.nuble",
            "admin_area",
            {"area_km2": Decimal("13089.22")},
            SEPTEMBER_6_2018_IN_CHILE,
            None,
        ),
        AttributeVersion("cl.commune.chillan", "admin_area", {}, None, None),
        AttributeVersion(
            "cl.machine.m2",
            "machine",
            {
                "status": "reserve",
                "units": 2,
                "hybrid": False,
                "commissioned": date(2010, 1, 1),
                "inspected": datetime(2023, 5, 2, 14, 30, tzinfo=UTC),
                "technology": "hydro",
                "backs_up": "cl.machine.m1",
            },
            datetime(2021, 1, 1, 3, tzinfo=UTC),
            datetime(2024, 7, 1, 4, tzinfo=UTC),
        ),
    )


def test_a_hierarchy_file_holds_edges_and_an_empty_parent_makes_a_root(folder: Folder) -> None:
    folder.write(
        "hierarchy/geo_admin.tsv",
        "child|parent|valid_from|valid_to",
        "cl.commune.chillan|cl.province.nuble||2018-09-06",
        "cl.commune.chillan|cl.province.diguillin|2018-09-06|",
    )
    folder.write(
        "hierarchy/site_composition.tsv", "child|parent|valid_from|valid_to", "cl.site.s|||"
    )

    desired = read_folder(folder.root).desired_state()

    assert desired.edges == (
        Edge(
            "geo_admin", "cl.commune.chillan", "cl.province.nuble", None, SEPTEMBER_6_2018_IN_CHILE
        ),
        Edge("geo_admin", "cl.commune.chillan", "cl.province.diguillin", SEPTEMBER_6_2018_IN_CHILE),
        Edge("site_composition", "cl.site.s", None),
    )


def test_a_relation_file_holds_the_entities_keys_and_the_other_columns_values(
    folder: Folder,
) -> None:
    folder.write(
        "relation/supply.tsv",
        "site|machine|valid_from|valid_to|share",
        "cl.site.s|cl.machine.m1|2015-03-01||1",
    )

    desired = read_folder(folder.root).desired_state()

    assert desired.relations == (
        RelationVersion(
            "supply",
            {"machine": "cl.machine.m1", "site": "cl.site.s"},
            {"share": Decimal(1)},
            datetime(2015, 3, 1, 3, tzinfo=UTC),
        ),
    )


def test_an_alias_file_is_named_after_its_scheme(folder: Folder) -> None:
    folder.write(
        "alias/cl.cut.tsv",
        "key|code|valid_from|valid_to",
        "cl.commune.chillan|08401||2018-09-06",
        "cl.commune.chillan|16101|2018-09-06|",
    )

    desired = read_folder(folder.root).desired_state()

    assert desired.aliases == (
        Alias("cl.commune.chillan", "cl.cut", "08401", None, SEPTEMBER_6_2018_IN_CHILE),
        Alias("cl.commune.chillan", "cl.cut", "16101", SEPTEMBER_6_2018_IN_CHILE, None),
    )


@pytest.mark.usefixtures("registry")
def test_folders_sync_into_the_registry_that_their_desired_states_written_in_python_make() -> None:
    datasets = [CL_CURATED, TEST_SAMPLE, TEST_OTHER]

    read = [read_folder(DATA / desired.dataset.key).desired_state() for desired in datasets]
    created = [sync(desired).created for desired in read]

    assert [desired.dataset for desired in read] == [desired.dataset for desired in datasets]
    assert [len(keys) for keys in created] == [1, 9, 1]
    assert [sync(desired) for desired in datasets] == [
        Plan(desired.dataset.key, executed=True) for desired in datasets
    ]


def test_unparsable_values_are_reported_with_their_file_line_and_column(folder: Folder) -> None:
    path = folder.write(
        "attribute/machine.tsv",
        "key|valid_from|valid_to|capacity_mw|status|hybrid|technology",
        "cl.machine.m1|2015-03-01||lots|operating|maybe|nuclear",
        "cl.machine.m2|2010-13-01|||reserve||",
        "cl.machine.m3|2021-01-01|2020-01-01||reserve||",
        "|||||true|",
        "cl.machine.m5|||1|operating|||8",
        "cl.machine.m6|||1|operating|false|solar",
    )

    reading = read_folder(folder.root)

    assert reading.problems == (
        Problem(path, 2, "capacity_mw", "'lots' is not a number"),
        Problem(path, 2, "hybrid", "'maybe' is not true or false"),
        Problem(path, 2, "technology", "the code table technology has no code nuclear"),
        Problem(path, 3, "valid_from", "'2010-13-01' is not a date or an ISO timestamp"),
        Problem(
            path,
            4,
            "valid_to",
            "the period from 2021-01-01 to 2020-01-01 is empty: it must end after it starts",
        ),
        Problem(path, 5, "key", "a value is required"),
        Problem(path, 5, "status", "a value is required"),
        Problem(path, 6, None, "the line has 8 cells, but the header has 7 columns"),
    )
    assert str(reading.problems[0]) == f"{path}:2: capacity_mw: 'lots' is not a number"
    assert reading.state is not None
    assert reading.state.attributes == (
        AttributeVersion(
            "cl.machine.m6",
            "machine",
            {
                "capacity_mw": Decimal(1),
                "status": "operating",
                "hybrid": False,
                "technology": "solar",
            },
        ),
    )
    with pytest.raises(DataContractError) as error:
        reading.desired_state()
    assert error.value.problems == list(reading.problems)


def test_unknown_missing_repeated_and_unnamed_columns_are_reported_on_the_header(
    folder: Folder,
) -> None:
    machine = folder.write(
        "attribute/machine.tsv",
        "key|valid_from|valid_to|mw|capacity_mw|capacity_mw",
        "cl.machine.m1|||1|1|1",
    )
    supply = folder.write("relation/supply.tsv", "machine|valid_from|share", "cl.machine.m1||1")
    alias = folder.write(
        "alias/cl.cut.tsv", "key|code||valid_from|valid_to", "cl.commune.chillan|16101||2018-09-06|"
    )

    reading = read_folder(folder.root)

    assert reading.problems == (
        Problem(alias, 1, None, "column 3 of the header has no name"),
        Problem(
            machine,
            1,
            "mw",
            "unknown column; this file's columns are key, valid_from, valid_to, capacity_mw,"
            " status, units, efficiency, hybrid, commissioned, inspected, technology, backs_up",
        ),
        Problem(machine, 1, "capacity_mw", "the column appears more than once"),
        Problem(machine, 1, "status", "a required column is missing"),
        Problem(supply, 1, "site", "a required column is missing"),
        Problem(supply, 1, "valid_to", "a required column is missing"),
    )
    assert reading.state is not None
    assert reading.state.facts() == []


def test_unknown_files_are_reported_and_the_rest_of_the_folder_is_still_read(
    folder: Folder,
) -> None:
    folder.write("README.md", "# test.sample")
    folder.write("geometry/site.tsv", "key|valid_from|valid_to|geom")
    folder.write("entity/facility.tsv", "key|name|exists_from|exists_to")
    folder.write("entity/old/site.tsv", "key|name|exists_from|exists_to")
    folder.write("entity/planet.tsv", "key|name|exists_from|exists_to", "earth|Earth||")
    folder.write("entity/region.tsv", "key|name|exists_from|exists_to", "cl.region.biobio|Biobío||")
    folder.write("entity/sites.csv", "key,name")
    folder.write("attribute/region.tsv", "key|valid_from|valid_to")
    folder.write("hierarchy/geo.tsv", "child|parent|valid_from|valid_to")
    folder.write("relation/ownership.tsv", "owner|valid_from|valid_to")
    folder.write(".gitkeep")

    reading = read_folder(folder.root)

    dataset_folder = (
        "a dataset folder holds only _dataset.tsv and the folders alias, attribute, entity,"
        " hierarchy and relation"
    )
    entity_folder = "the entity folder holds only <entity type>.tsv files"
    assert [
        (p.file.relative_to(folder.root), p.line, p.column, p.message) for p in reading.problems
    ] == [
        (Path("README.md"), None, None, f"unknown file; {dataset_folder}"),
        (
            Path("attribute/region.tsv"),
            None,
            None,
            "the entity type region declares no attributes of its own; its attributes are in"
            " attribute/admin_area.tsv",
        ),
        (
            Path("entity/facility.tsv"),
            None,
            None,
            "facility is an abstract type, so no entity has it as its own type; claim each"
            " entity in the file of its own type",
        ),
        (Path("entity/old"), None, None, f"unknown folder; {entity_folder}"),
        (Path("entity/planet.tsv"), None, None, "there is no entity type planet"),
        (Path("entity/sites.csv"), None, None, f"unknown file; {entity_folder}"),
        (Path("geometry"), None, None, f"unknown folder; {dataset_folder}"),
        (Path("hierarchy/geo.tsv"), None, None, "there is no hierarchy geo"),
        (Path("relation/ownership.tsv"), None, None, "there is no relation ownership"),
    ]
    assert reading.state is not None
    assert reading.state.claims == (Claim("cl.region.biobio", "region", "Biobío"),)


def test_dataset_file_problems_leave_the_folder_without_a_desired_state(folder: Folder) -> None:
    dataset = folder.write(
        "_dataset.tsv",
        "field|value",
        "kind|weird",
        "priority|high",
        "timezone|Mars/Olympus",
        "colour|blue",
        "kind|curated",
    )
    region = folder.write(
        "entity/region.tsv", "key|name|exists_from|exists_to", "cl.region.biobio||"
    )

    reading = read_folder(folder.root)

    assert reading.problems == (
        Problem(dataset, 2, "value", "the kind must be curated, source or derived, not 'weird'"),
        Problem(dataset, 3, "value", "the priority must be a whole number, not 'high'"),
        Problem(dataset, 4, "value", "'Mars/Olympus' is not a known time zone"),
        Problem(
            dataset,
            5,
            "field",
            "unknown field; the fields are key, kind, priority, timezone and description",
        ),
        Problem(dataset, 6, "field", "the field kind appears more than once"),
        Problem(dataset, None, None, "the field key is missing"),
        Problem(region, 2, "name", "a value is required"),
    )
    assert reading.state is None


def test_a_folder_without_a_dataset_file_is_not_a_dataset_folder(folder: Folder) -> None:
    (folder.root / "_dataset.tsv").unlink()
    folder.write("entity/region.tsv", "key|name|exists_from|exists_to", "cl.region.biobio|Biobío||")
    missing = folder.root.parent / "missing"

    assert read_folder(folder.root).problems == (
        Problem(
            folder.root / "_dataset.tsv",
            None,
            None,
            "there is no _dataset.tsv, so this is not a dataset folder",
        ),
    )
    assert read_folder(missing) == FolderReading(
        missing, None, (Problem(missing, None, None, "there is no such folder"),)
    )


def test_each_files_expected_header_follows_from_the_catalog(folder: Folder) -> None:
    assert header("_dataset.tsv") == ("field", "value")
    assert header("entity/site.tsv") == ("key", "name", "exists_from", "exists_to")
    assert header("attribute/site.tsv") == (
        "key",
        "valid_from",
        "valid_to",
        "capacity_mw",
        "status",
    )
    assert header("hierarchy/geo_admin.tsv") == ("child", "parent", "valid_from", "valid_to")
    assert header("relation/supply.tsv") == ("machine", "site", "valid_from", "valid_to", "share")
    assert header("alias/cl.cut.tsv") == ("key", "code", "valid_from", "valid_to")
    with pytest.raises(LookupError, match=r"^there is no entity type planet$"):
        header("entity/planet.tsv")
    with pytest.raises(LookupError, match=r"^unknown file; a dataset folder holds only"):
        header("geometry/site.tsv")


SITES = """
    from combupy import models


    class Site(models.EntityType):
        capacity_mw = models.Numeric(null=True)
        {attribute}

        class Meta:
            code = "site"
"""


def test_adding_an_attribute_to_the_catalog_adds_its_column_to_the_expected_header(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COMBUPY_MODELS", "demo.models")
    project.write("demo/__init__.py", "")
    project.write("demo/models.py", SITES.format(attribute=""))
    folder = Folder(project.root / "data" / "test.sample")
    folder.write("_dataset.tsv", "field|value", "key|test.sample", "kind|curated")
    sites = folder.write(
        "attribute/site.tsv", "key|valid_from|valid_to|capacity_mw", "cl.site.s|2015-03-01||100"
    )
    before = header("attribute/site.tsv")
    assert read_folder(folder.root).problems == ()

    project.write("demo/models.py", SITES.format(attribute="status = models.Text()"))
    teardown()
    project.forget_modules()

    assert before == ("key", "valid_from", "valid_to", "capacity_mw")
    assert header("attribute/site.tsv") == (
        "key",
        "valid_from",
        "valid_to",
        "capacity_mw",
        "status",
    )
    assert read_folder(folder.root).problems == (
        Problem(sites, 1, "status", "a required column is missing"),
    )


def test_an_attribute_or_relation_column_cant_take_the_name_of_a_period_column(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    project.write(
        "demo.py",
        """
        from combupy import models


        class Site(models.EntityType):
            valid_from = models.Date()

            class Meta:
                code = "site"


        class Supply(models.Relation):
            site = models.Reference(Site)
            valid_to = models.Date()

            class Meta:
                code = "supply"
        """,
    )
    monkeypatch.setenv("COMBUPY_MODELS", "demo")

    with pytest.raises(CatalogError) as error:
        combupy.setup()

    assert error.value.problems == [
        "demo.Site.valid_from: combupy uses the name valid_from itself, so an attribute can't"
        " have it",
        "demo.Supply.valid_to: combupy uses the name valid_to itself, so a relation's column"
        " can't have it",
    ]


def test_lines_may_end_in_crlf_blank_ones_are_skipped_and_cells_are_trimmed(
    folder: Folder,
) -> None:
    path = folder.write("entity/region.tsv")
    path.write_bytes(
        b"\xef\xbb\xbfkey\tname\texists_from\texists_to\r\n"
        b"\r\n"
        b"cl.region.biobio\tB\xedob\xedo\t\t\r\n"
        b"\t\t\t\r\n"
        b"cl.region.nuble\t \xc3\x91uble \t2018-09-06\t\r\n"
    )

    reading = read_folder(folder.root)

    assert reading.problems == (Problem(path, 3, None, "the line is not UTF-8 text"),)
    assert reading.state is not None
    assert reading.state.claims == (
        Claim("cl.region.nuble", "region", "Ñuble", SEPTEMBER_6_2018_IN_CHILE),
    )
