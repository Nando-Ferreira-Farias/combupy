# Tickers are data, while entity types are code

Entity types, attributes, relations and hierarchies are declared as Python classes, like Django models, and change through migrations. Tickers are rows created at runtime, through the Python API or `tickers.tsv`. Ticker counts grow with the data a project ingests, not with its code, and adding a ticker must not require a release or a migration. The data table a ticker names is created automatically the first time a ticker uses it.

## Consequences

Ticker structure is checked at runtime. A ticker's code, value type, time axis mode and data table are frozen once it has series. Dimensions can be added, with a default value for existing series.
