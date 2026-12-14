# The registry's rules live in Python, not in a database extension

combupy re-implements combu, a PostgreSQL extension whose rules lived in SQL and PL/pgSQL. Here the rules (abstract types, hierarchy rules, cycles, typed references, priority, claim resolution) live in Python. The reason is to ship as a `pip install` framework that works on any PostgreSQL, managed services included, and that users can extend in Python like Django. The one rule the database keeps is non-overlapping validity periods ([ADR-0002](0002-postgresql-via-sqlalchemy.md)).

Foreign keys only backstop references: a Python rule refuses a write first, and the foreign key catches what gets past it, such as a write that races the rule. `series_entity`'s foreign key to `entity` is the backstop of the rule that an entity that series use is never removed.

## Consequences

The combu extension and its combu-py client are reference material only: combupy is written from scratch and never installs them. A client that writes to the database directly, without combupy, bypasses every rule except the period constraints and the foreign keys.
