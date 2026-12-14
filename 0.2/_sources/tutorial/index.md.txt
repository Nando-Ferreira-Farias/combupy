---
description: A step-by-step walk from `combupy startproject` through declaring a catalog, migrating, applying a curated dataset, reading the registry as of an instant, and loading and querying time series on its entities.
---

# Tutorial

This tutorial builds `grid`, a small registry of Chile's regions, communes and power plants. It
takes you through the whole loop of combupy: you start a project, declare its catalog, migrate a
database, apply a curated dataset, and read the registry as it stood at an instant. Then you add
time series: the hourly generation of the power plants, which you load and query through the
registry's hierarchy.

The data tells of a real change. On 6 September 2018, Chile created the Ñuble region out of part
of the Biobío region, and communes such as Chillán moved from one region to the other. The
registry keeps both versions of where Chillán was, so you can ask where it was at any instant. The
power plants are examples.

## Before you start

You need:

- Python 3.12 or later, with combupy installed: `pip install combupy`, preferably in a virtual
  environment;
- a PostgreSQL database, version 15 or later, on your machine or on a managed service, that you
  own. combupy creates the `btree_gist` extension in it if it isn't there yet.

The last part, on time series, also needs the `timeseries` extra, `pip install
"combupy[timeseries]"`, and a database with TimescaleDB available, such as the
`timescale/timescaledb-ha` Docker image or Timescale's own service.

Every step of the tutorial runs in combupy's continuous integration, so what you read here is what
combupy does.

```{toctree}
:maxdepth: 1

project
catalog
dataset
reads
timeseries
```
