"""The test project's catalog: Chile's administrative areas, and facilities (sites, machines)."""

from __future__ import annotations

from combupy import models


class AdminArea(models.EntityType):
    class Meta:
        code = "admin_area"
        name = "Administrative area"
        abstract = True


class Country(AdminArea):
    class Meta:
        code = "country"
        name = "Country"


class Region(AdminArea):
    class Meta:
        code = "region"
        name = "Region"


class Province(AdminArea):
    class Meta:
        code = "province"
        name = "Province"


class Commune(AdminArea):
    class Meta:
        code = "commune"
        name = "Commune"


class Facility(models.EntityType):
    class Meta:
        code = "facility"
        name = "Facility"
        abstract = True


class Site(Facility):
    class Meta:
        code = "site"
        name = "Site"


class Machine(Facility):
    class Meta:
        code = "machine"
        name = "Machine"


class GeoAdmin(models.Hierarchy):
    class Meta:
        code = "geo_admin"
        name = "Administrative divisions"
        rules = ((None, Country), (Country, Region), (Region, Province), (Province, Commune))


class SiteComposition(models.Hierarchy):
    """Sites are roots or sit within larger sites, and machines sit in sites."""

    class Meta:
        code = "site_composition"
        name = "Site composition"
        rules = ((None, Site), (Site, Site), (Site, Machine))


class FacilitiesInCommunes(models.HierarchyRules):
    """Facilities sit in communes: a rule for the administrative divisions, as a facilities part
    of a catalog would declare it. It names the abstract type, so it holds for sites and
    machines."""

    class Meta:
        hierarchy = GeoAdmin
        rules = ((Commune, Facility),)


class MachineGroup(Facility):
    """A group of a site's machines, such as a block of a solar park."""

    class Meta:
        code = "machine_group"
        name = "Machine group"


class MachineGroups(models.HierarchyRules):
    """Machine groups: a level that a catalog inserts between sites and their machines."""

    class Meta:
        hierarchy = SiteComposition
        rules = ((Site, MachineGroup), (MachineGroup, Machine))
