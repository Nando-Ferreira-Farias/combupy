# TimescaleDB is required for time series only

Time series are stored in TimescaleDB hypertables, and combupy refuses to create them without TimescaleDB. The registry alone runs on plain PostgreSQL, so a project that only needs the registry can still use a managed database without TimescaleDB. Time series come with the `combupy[timeseries]` extra, and `migrate` checks for TimescaleDB before it creates a hypertable.
