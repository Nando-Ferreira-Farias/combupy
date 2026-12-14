---
description: The query model's JSON shape - every object and field of a query, its short forms, and its JSON Schema, generated from the model.
---

# The query model

A query of a ticker's points is a JSON object, which the query model (`combupy.timeseries.Query`,
a Pydantic model) reads and checks. The Python builder, `combupy.timeseries.query`, builds the
same model, so a query reads the same whichever way it is written. The
{doc}`query model topic guide </topics/queries>` explains what each part does, with examples.

```json
{
  "ticker": "POWERGEN",
  "from": "2026-01-15",
  "until": "2026-01-16",
  "dimensions": {
    "power_plant": {"reduce": "sum", "under": {"entity": "cl.region.biobio", "hierarchy": "geo_admin"}}
  },
  "resample": {"every": "1 day", "agg": "sum"}
}
```

From Python, `Query.model_validate_json(text)` reads a query from JSON, `read_points(query)` reads
its points, and `query.model_dump_json(exclude_defaults=True)` writes it back as JSON:

```python
from combupy.timeseries import Query, read_points

result = read_points(Query.model_validate_json(text))
```

Reading JSON checks the query's shape, and raises `pydantic.ValidationError` with every mistake,
each located in the query. Reading the query's points then checks it against the ticker's
definition, and raises `combupy.timeseries.QueryError` with every problem: a dimension without an
operation or one the ticker lacks, an operation unfit for its dimension, an issue mode on a
single-axis ticker, or a reduction or resampling of values that aren't numbers.

## Objects and fields

This section is generated from the query model. A field left out of its object takes its
default, and None in a description is JSON's `null`. Instants are ISO timestamps, or plain dates,
such as `2026-01-15`: a plain date or a timestamp without an offset is local to the query's time
zone. Unknown fields are refused, in every object.

```{combupy-query-model}
Query
WrittenOperation
Operation
Filter
Keep
Reduce
Pivot
Values
Under
IssueMode
KnownAt
IssuedAt
Resample
DimensionValue
DimensionValueList
Instant
Aggregation
```

## Short forms

Each operation has an object form, which names the operation by its key. A query may also write
an operation in a shorter form, which the JSON Schema describes too, and the query model reads
each as its object form, so the query reads back the same however it was written:

- a value, or a list of values, is a filter;
- the words `keep` and `pivot` are the operation over every value of the dimension. They are
  reserved: a filter by the value `keep` or `pivot` is written as a list, `["keep"]`, or as an
  object;
- wherever a list of values goes, in `filter`, `include` and `exclude`, one value stands for a list
  of it.

```{combupy-query-short-forms}
"diesel"
23234
["diesel", "fuel_oil"]
"keep"
"pivot"
["keep"]
{"filter": "diesel"}
{"keep": {"exclude": "diesel"}}
{"reduce": "sum", "include": ["diesel", "fuel_oil"]}
{"pivot": {"include": "avg"}}
```

An `under` selector goes beside the operation's key, so only the object form carries one:
`{"keep": {}, "under": {"entity": "cl.region.nuble", "hierarchy": "geo_admin"}}`.

An entity dimension's value is the entity's key, a string, or its id, an integer. A value
dimension's values are strings: filtering one by a number is refused.

## The JSON Schema

`Query.model_json_schema()` gives the query model's JSON Schema:

```{combupy-query-schema}
```
