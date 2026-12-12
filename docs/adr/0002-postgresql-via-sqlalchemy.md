# PostgreSQL only, through SQLAlchemy, with exclusion constraints for periods

combupy stores everything in PostgreSQL 15 or later through SQLAlchemy 2, and supports no other database. Python enforces the rules, but two writers running at once could still create overlapping versions. Postgres therefore keeps a `btree_gist` exclusion constraint (`... WITH =, valid WITH &&`) on every versioned fact. Exclusion constraints work on PostgreSQL 15 and later, so combupy avoids PostgreSQL 18's `WITHOUT OVERLAPS` keys, which managed services rarely offer yet.

## Considered options

- **PostgreSQL + SQLite:** rejected. All overlap checks would move to Python, which is unsafe with concurrent writers, and two dialects would need testing.
- **Pluggable storage backends:** rejected as too much work before the framework is useful.
