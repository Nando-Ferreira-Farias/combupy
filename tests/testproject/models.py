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
