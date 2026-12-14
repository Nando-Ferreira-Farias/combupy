---
description: Datasets, claims and priority, facts and their versions, the registry's rules, and how a sync plans and carries out a dataset's changes - from Python with sync, sync_all and Writer.
---

# Datasets and sync

Every fact in the registry comes from a dataset, and several datasets may state facts about the
same entity. This guide describes datasets, how the registry resolves what they say, and how a
sync changes a dataset's facts. {doc}`data-contract` describes the folders that the `combupy`
commands sync.

## Datasets

A **dataset** is a source of facts: a folder curated by hand, a loader that reads another system,
or a derivation. In Python it is a `combupy.sync.Dataset`:

```python
from combupy.sync import Dataset

Dataset("cen.plants", kind="source", priority=100, description="The grid operator's plants.")
```

- `key` names the dataset, and is unique in the registry.
- `kind` is `curated`, `source` or `derived`.
- `priority` ranks the dataset, 0 by default. When datasets disagree, readers see the dataset with
  the lowest priority number; ties go to the dataset key that sorts first.
- `timezone`, when given, is the time zone of the dataset's plain dates, instead of `TIME_ZONE`.
- `description` says what the dataset holds.

A dataset keeps its own versions of every fact it states, and owns exactly those: a sync of one
dataset never changes another dataset's facts.

## Claims, names and lifetimes

A **claim** is a dataset's statement that an entity exists, with the name and the lifetime that
dataset gives it. Several datasets may claim the same key, and then share one entity:

- the entity's name comes from its highest-priority claim;
- its entity type is the most specific type its claims give it;
- its lifetime runs from the earliest start of its claims to the latest end, gaps included;
- the entity goes when its last claim goes.

A key never means two kinds of thing: the types that its claims give it, and the type the entity
already has, lie on one lineage, a type and the types above it. So a claim may narrow an entity to
a subtype of its type, as {doc}`/howto/split-an-entity-type` does, and the entity keeps its key, its
id and its facts, but no claim may give it a type off that lineage, such as another subtype.

## Facts and versions

A **fact** is anything a dataset states about entities for a validity period: a claim, a version of
an entity's attributes, an edge of a hierarchy, a version of a relation, or an alias. A
**validity period** is the half-open interval `[from, to)`, where an open end means "since always"
or "until further notice".

A **version** is a fact's value over one validity period. A change closes the current version and
opens a new one, so the registry keeps the history: readers can still ask what was true before.

## The rules

combupy checks the registry's rules on every write, against the registry as the write would leave
it, and reports every violation together rather than stopping at the first:

- a dataset claims a key once, of an entity type of the catalog; the types of a key's claims, and
  the type the entity already has, lie on one lineage; and no entity's own type is abstract;
- one dataset's versions of a fact never overlap;
- every fact lies within the lifetimes of the entities it names, which some dataset must claim;
- a reference, whether a `Reference` attribute or a relation's entity column, names an entity of
  the required type or a subtype of it, and a `Code` attribute a code of its code table;
- an edge follows its hierarchy's rules, a child has one parent at a time in each dataset, and no
  loop of edges, from any datasets, shares an instant;
- an alias means one entity at a time, across all datasets;
- with `TIMESERIES` on, no entity that series use loses its last claim: delete those series, or
  their tickers, first. A sync that removes entities reads the time-series catalog to find those
  series, so `combupy migrate` must have made it (see {doc}`timeseries`).

A rule broken because another dataset changed, such as an edge under an entity whose last claim a
sync removes, names both datasets. So a dataset can't remove an entity, or shorten its lifetime,
while another dataset's facts still need it.

## Desired state, plan and sync

A **desired state** is everything one dataset states, as it should stand in the registry: its
claims, attribute versions, edges, aliases and relation versions. References are keys, which may
name entities that only other datasets claim, and instants may be written as reads take them.

```python
from combupy.sync import AttributeVersion, Claim, Dataset, DesiredState, Edge, sync
from grid.models import GeoAdmin, PowerPlant

desired = DesiredState(
    Dataset("cen.plants", kind="source", priority=100),
    claims=[Claim("cl.plant.chillan_solar", PowerPlant, "PFV Chillán", start="2016-04-01")],
    attributes=[
        AttributeVersion(
            "cl.plant.chillan_solar",
            PowerPlant,
            {"capacity_mw": 9, "technology": "solar"},
            start="2016-04-01",
        )
    ],
    edges=[Edge(GeoAdmin, "cl.plant.chillan_solar", "cl.commune.chillan", start="2016-04-01")],
)
plan = sync(desired)
```

An `AttributeVersion` holds the attributes of the one entity type that declares them, given as its
class or its code. `Alias(key, scheme, code, start, end)` and
`RelationVersion(relation, entities, columns, start, end)` state the other kinds of fact.

A **sync** makes the dataset's facts in the registry match its desired state exactly. It compares
them version by version, and its **plan** lists what it does:

- a version that stays the same: nothing;
- a version whose start and values stay, and whose end moves: a **close**, to an earlier end, a
  later one or an open one;
- anything else: a **delete** of the old version and an **insert** of the new one.

The plan, a `combupy.sync.Plan`, also lists the entities the sync creates and removes, and any
change of the dataset's priority, which may change what readers see.

A sync runs in one transaction. It takes a lock that makes syncs of the registry run one at a time,
while reads carry on; loads the registry's state; plans; resolves every entity as the plan would
leave it; and checks the rules on that state. With no violation, it writes the plan and the
resolved names and lifetimes, and returns the plan. Otherwise it changes nothing and raises
`combupy.sync.RuleViolationError`, whose `violations` lists every one.

- `sync(desired, dry_run=True)` changes nothing, and returns the plan with its violations.
- `sync(desired, no_delete=True)` keeps the versions the desired state leaves out, instead of
  deleting them. A version that the desired state replaces, with a version of the same fact that
  overlaps it (or another claim of the key), still goes.
- Syncing a dataset's empty desired state, `DesiredState(dataset)`, removes all its facts.

`sync_all(desired_states)` syncs several datasets as one write: one lock, one check of the rules on
the registry as they all leave it, and one transaction. Datasets that reference each other's
entities, such as a source placing its plants in a curated dataset's communes, then sync in any
order, and a broken rule in any of them changes none. It returns each dataset's plan, in the order
given. `combupy apply` syncs every folder it applies this way.

## Versioned writes

A loader or a test often changes a few facts rather than stating a dataset's whole desired state.
`combupy.sync.Writer` changes a dataset fact by fact:

```python
from combupy.sync import Dataset, Writer

writer = Writer(Dataset("cen.plants", kind="source", priority=100))
writer.claim("cl.plant.chillan_solar", PowerPlant, "PFV Chillán", start="2016-04-01")
writer.set("cl.plant.chillan_solar", "2024-06-01", capacity_mw=15)
writer.move("cl.plant.chillan_solar", GeoAdmin, "cl.commune.chillan", "2016-04-01")
writer.add_alias("cl.plant.chillan_solar", "cen.id", "PFV-0042", start="2016-04-01")
writer.end_alias("cen.id", "PFV-0042", "2024-01-01")
writer.retire("cl.plant.chillan_solar", "2040-01-01")
```

Each write is a sync of the dataset, with its facts as they stand and the write's change: it plans
the same inserts, closes and deletes, checks the same rules, runs in one transaction and returns
its plan. `Writer(dataset, dry_run=True)` changes nothing.

A change from an instant closes the dataset's version in force then, and opens a new one that runs
to the old version's end; later versions stay as they are. With no version in force, `set` and
`move` open one that runs until the next version, or the end of the entity's lifetime. `retire`
ends the dataset's claim at the instant, with its versions of every fact about the entity, and
removes their later versions.

The writer stores its dataset as it is given, as a sync does: give the dataset's priority, time
zone and description as they should stand.
