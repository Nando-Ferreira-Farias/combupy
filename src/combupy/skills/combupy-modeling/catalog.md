# Declaring a catalog

Every declaration is a class in a MODELS module, with an inner `Meta`. Where a declaration names
another (a `Code` attribute's table, a `Reference` column's entity type, a hierarchy rule's types,
a `HierarchyRules` class's hierarchy), it takes the class or its code: a code can name a
declaration that comes later in the module. The examples below are one models module, Chile's
administrative areas and power plants, in order.

## Entity types

An **entity type** is a subclass of `models.EntityType`. `Meta.code` is required and permanent;
`Meta.name` defaults to the code. Subclassing another entity type makes it the parent type.

```python
from combupy import models


class AdminArea(models.EntityType):
    area_km2 = models.Numeric(null=True)

    class Meta:
        code = "admin_area"
        name = "Administrative area"
        abstract = True


class Country(AdminArea):
    class Meta:
        code = "country"
        name = "Country"


class Region(AdminArea):
    capital = models.Reference("commune", null=True)

    class Meta:
        code = "region"
        name = "Region"


class Commune(AdminArea):
    class Meta:
        code = "commune"
        name = "Commune"
```

A commune has `area_km2`, declared by its parent type, and a region has `area_km2` and `capital`.

## Attributes

An **attribute** is declared in the entity type's class body, by its type:

| Declaration | Python value | Data file cell |
| --- | --- | --- |
| `models.Text()` | `str` | text |
| `models.Integer()` | `int` | `42` |
| `models.Numeric()` | `Decimal` (exact) | `690.5` |
| `models.Float()` | `float` | `0.93` |
| `models.Boolean()` | `bool` | `true` or `false` |
| `models.Date()` | `date` | `2018-09-06` |
| `models.Timestamp()` | `datetime` (UTC) | a date (local midnight) or an ISO timestamp |
| `models.Code(table)` | the code (`str`) | a code of the **code table** |
| `models.Reference(entity_type)` | the entity's key (`str`) | a key of an entity of that type or a subtype |

Each takes `null=True` to let a version leave it empty.

## Code tables

A **code table** is a subclass of `models.CodeTable`, whose `Meta.codes` lists (code, name) pairs
or maps names by code. Migrations insert, rename and remove its codes.

```python
class Technology(models.CodeTable):
    class Meta:
        code = "technology"
        codes = [("solar", "Solar PV"), ("wind", "Wind"), ("hydro", "Hydro")]


class Company(models.EntityType):
    class Meta:
        code = "company"
        name = "Company"


class Plant(models.EntityType):
    technology = models.Code(Technology)
    capacity_mw = models.Numeric()
    commissioned = models.Date(null=True)

    class Meta:
        code = "plant"
        name = "Power plant"
```

## Hierarchies and hierarchy rules

A **hierarchy** is a subclass of `models.Hierarchy`, whose `Meta.rules` lists its hierarchy rules
as (parent type, child type) pairs, `None` as the parent type of a root type. A subclass of
`models.HierarchyRules` adds rules to a hierarchy, such as one another module declares.

```python
class GeoAdmin(models.Hierarchy):
    class Meta:
        code = "geo_admin"
        name = "Administrative divisions"
        description = "Chile's regions and communes, and the plants in them."
        rules = [(None, Country), (Country, Region), (Region, Commune)]


class PlantsInCommunes(models.HierarchyRules):
    class Meta:
        hierarchy = GeoAdmin
        rules = [(Commune, Plant)]
```

## Relations

A **relation** is a subclass of `models.Relation`. Its `Reference` columns are its entity columns;
its other columns are declared like attributes.

```python
class Ownership(models.Relation):
    owner = models.Reference(Company)
    plant = models.Reference(Plant)
    share = models.Numeric()

    class Meta:
        code = "ownership"
```

## Reading the catalog back

Readers query the registry through the classes: `Commune.objects.as_of("2019-06-01")` gives the
communes that exist at that **as-of instant**, `GeoAdmin.objects.as_of("2019-06-01").tree()` the
hierarchy as it stood then, and `Ownership.objects.as_of("2019-06-01")` every dataset's ownership
rows. `python -m pydoc` on `combupy.query`, `combupy.hierarchies` and `combupy.relations` gives the
rest.
