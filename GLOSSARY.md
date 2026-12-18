# combupy

A temporal, multi-source registry of real-world entities, together with the time series that
describe them. Readers ask what was true at an instant, according to the best source.

## Registry

**Entity**:
A real-world thing tracked over time, with a permanent identity that never changes.
_Avoid_: object, item, record

**Key**:
An entity's permanent, human-readable identifier, unique in the registry (e.g. `cl.commune.chillan`).
_Avoid_: slug, external code

**Entity type**:
A kind of entity. Types form a tree, and an entity of a subtype also counts as its parent type.
_Avoid_: class, category, kind

**Abstract type**:
An entity type that only groups subtypes. No entity has it as its own type.

**Lifetime**:
The period during which an entity exists.
_Avoid_: lifespan, existence

**Attribute**:
A typed fact about entities of one entity type, versioned over time. It suits values that rarely
change, such as a plant's nominal power.
_Avoid_: property, field

**Relation**:
A typed, time-bound link between several entities that a hierarchy cannot hold, such as a line's
two ends or an ownership share.
_Avoid_: association, link

**Code table**:
A fixed reference list of codes that attributes and relations point to, such as generation
technologies.
_Avoid_: enum, lookup

**Hierarchy**:
A named tree of entities that changes over time (e.g. `geo_admin`).
_Avoid_: taxonomy, tree

**Hierarchy rule**:
A (parent type, child type) pair a hierarchy allows. A rule with no parent type marks a root type.

**Edge**:
A dataset's statement that, during a validity period, one entity sits under another in a hierarchy.
_Avoid_: parent link

**Ancestor**:
An entity above another in a hierarchy at an instant, asked for by entity type, never by depth.

**Alias**:
Another system's code for an entity. An alias means one entity at a time.
_Avoid_: external id, mapping

**Alias scheme**:
The other system whose code an alias is, such as `cl.cut`, Chile's territorial codes.
_Avoid_: namespace, code system

**Catalog**:
A project's declared structure: its entity types, attributes, relations, code tables, hierarchies
and hierarchy rules.
_Avoid_: schema, metadata

## Sources and time

**Dataset**:
A source of facts, such as a curated folder, a loader or a derivation. It keeps its own versions of
every fact it states.
_Avoid_: provider, feed

**Priority**:
A dataset's rank. When datasets disagree, readers see the dataset with the lowest priority number.
_Avoid_: weight, rank

**Claim**:
A dataset's statement that an entity exists, with the name and lifetime that dataset gives it.
_Avoid_: assertion

**Fact**:
Anything a dataset states about entities for a validity period: a claim, an attribute, an edge, a
relation or an alias.
_Avoid_: record, row

**Version**:
A fact's value over one validity period. A change closes the current version and opens a new one.
_Avoid_: revision

**Validity period**:
The half-open interval `[from, to)` during which a version holds. An open end means "until further
notice".
_Avoid_: range, window

**As-of instant**:
The instant a registry read looks at.
_Avoid_: snapshot date

## Changing data

**Desired state**:
Everything a dataset states, as it should stand in the registry.

**Sync**:
Making a dataset's facts in the registry match its desired state exactly, leaving every other
dataset as it is.
_Avoid_: import, load, upsert

**Plan**:
The inserts, closes and deletes a sync or apply would make, shown before they are executed.
_Avoid_: diff, changeset

**Data contract**:
The file format a desired state is written in: one folder of TSV files per dataset.
_Avoid_: import format

**Ticker files**:
A project's tickers and their dimensions, declared as TSV files beside its dataset folders.
_Avoid_: ticker catalog

**Ticker plan**:
The tickers an apply would create, update, give new dimensions or delete to match the ticker files,
shown before they are executed.

## Time series

**Ticker**:
A kind of time series, defined by its dimensions, unit, value type and time axis mode (e.g.
`FPOWERGEN`).
_Avoid_: metric, indicator, variable

**Dimension**:
An axis that tells a ticker's series apart: either an entity dimension or a value dimension.
_Avoid_: tag, facet

**Entity dimension**:
A dimension whose values are entities of one entity type, such as `power_plant`.

**Value dimension**:
A dimension whose values are plain values, used where an entity would be overkill: a scenario such
as `scenario-avg`, or the source of the data.
_Avoid_: tag, scenario (as a concept of its own)

**Series**:
A ticker with one value chosen for each of its dimensions. Its points form one time series.
_Avoid_: signal, curve

**Point**:
One value of a series at a `ref_ts`, and at an `issue_ts` on a double-axis ticker.
_Avoid_: observation, sample, datapoint

**ref_ts**:
The instant a point is about.
_Avoid_: timestamp, valid time

**issue_ts**:
The instant a point was issued: a forecast's issue time, or a revision's publication time.
_Avoid_: vintage, publication date

**Time axis mode**:
Whether a ticker's points carry `ref_ts` only (single axis) or `ref_ts` and `issue_ts` (double
axis).

**Revision**:
A point of a series issued again for the same `ref_ts` at a later `issue_ts`, such as a corrected
measurement. A double-axis ticker keeps it beside the earlier issues.
_Avoid_: version (a registry fact's), correction

**Data table**:
Where a ticker's points are stored. Tickers whose points have the same value type and time axis
mode may share one.
_Avoid_: hypertable, point table

## Querying series

**Query**:
A request for a ticker's points over a `ref_ts` range that states exactly one operation for every
dimension.

**Filter**:
The dimension operation that keeps only the given values.

**Keep**:
The dimension operation that keeps every value as its own rows.

**Reduce**:
The dimension operation that aggregates a dimension away (sum, mean, min, max or count), over all
its values or only the included ones.

**Pivot**:
The dimension operation that turns a dimension's values into columns.

**Under**:
A selector on an entity dimension: the entities below a given entity in a hierarchy at an as-of
instant.

**Resample**:
Aggregating points into regular buckets of `ref_ts`, such as hourly points into daily totals.

**Issue mode**:
How a query reads a double-axis ticker's issues: as known at an instant, at one `issue_ts`, or
every issue.

**Known at**:
For a double-axis ticker, reading for each `ref_ts` the point with the latest `issue_ts` at or
before a given instant.
_Avoid_: latest vintage

## Serving over HTTP

**Built-in route**:
A route of combupy's HTTP API, which reads the registry or the time series as the Python API does.
A project serves them under a prefix of its choice.
_Avoid_: endpoint

**Project route**:
A route that a project declares itself, served beside the built-in routes.
_Avoid_: custom endpoint

**Server files**:
The files of a project's package that serve it over HTTP: the list of its routes, and its web
application for each kind of server.

**Point cap**:
The most rows that one answer of points over HTTP may hold. A query that would read more is
refused.
_Avoid_: point limit, max points
