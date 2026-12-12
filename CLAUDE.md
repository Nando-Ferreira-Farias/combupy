# combupy

combupy is a Django-style Python framework (PyPI: `combupy`) for a temporal, multi-source entity registry on PostgreSQL, with time series on TimescaleDB.

- **Feature behaviour:** the milestone's spec issue on GitHub is the source of truth, and each ticket points to its section.
- **Tests, the database, or registry edge cases:** read `docs/agents/development.md`.

## Agent skills

### Issue tracker

Issues are tracked in this repo's GitHub Issues, using the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Uses the five default triage labels: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Naming a domain concept, or changing an area an ADR covers: read `docs/agents/domain.md`. It is single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root.
