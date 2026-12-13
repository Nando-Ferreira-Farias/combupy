"""The test project's catalog: Chile's administrative areas, and facilities (sites, machines)
with the supply relation between machines and sites. Sites split into solar parks and wind farms.

Machines have an attribute of every type.
"""

from __future__ import annotations

from combupy import models


class AdminArea(models.EntityType):
    area_km2 = models.Numeric(null=True)

    class Meta:
        code = "admin_area"
        name = "Administrative area"
        abstract = True


class Country(AdminArea):
    currency = models.Text()
    timezone = models.Text()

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
    capacity_mw = models.Numeric(null=True)
    status = models.Text()

    class Meta:
        code = "site"
        name = "Site"


class SolarPark(Site):
    """A site of solar panels: a subtype that a catalog splits off `Site` once sites need telling
    apart."""

    tracking = models.Boolean(null=True)
    """Whether its panels track the sun."""

    class Meta:
        code = "solar_park"
        name = "Solar park"


class WindFarm(Site):
    class Meta:
        code = "wind_farm"
        name = "Wind farm"


class Technology(models.CodeTable):
    """Generation technologies."""

    class Meta:
        code = "technology"
        codes = (("solar", "Solar PV"), ("wind", "Wind"), ("hydro", "Hydro"))


class Machine(Facility):
    capacity_mw = models.Numeric(null=True)
    status = models.Text()
    units = models.Integer(null=True)
    efficiency = models.Float(null=True)
    hybrid = models.Boolean(null=True)
    commissioned = models.Date(null=True)
    inspected = models.Timestamp(null=True)
    technology = models.Code(Technology, null=True)
    backs_up = models.Reference(Facility, null=True)
    """The facility, a site or another machine, that the machine stands in for."""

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


class Supply(models.Relation):
    """A machine supplies a share of its output to a site, not necessarily its own."""

    machine = models.Reference(Machine)
    site = models.Reference(Site)
    share = models.Numeric()

    class Meta:
        code = "supply"
