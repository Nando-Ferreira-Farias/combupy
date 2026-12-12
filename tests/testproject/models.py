"""The test project's catalog: Chile's administrative areas, and facilities (sites, machines).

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


class Machine(Facility):
    capacity_mw = models.Numeric(null=True)
    status = models.Text()
    units = models.Integer(null=True)
    efficiency = models.Float(null=True)
    hybrid = models.Boolean(null=True)
    commissioned = models.Date(null=True)
    inspected = models.Timestamp(null=True)

    class Meta:
        code = "machine"
        name = "Machine"
