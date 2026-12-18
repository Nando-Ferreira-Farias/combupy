# Development

## Registry edge cases

combupy is written from scratch, but combu solved the same problems first. When a ticket covers registry behaviour (validity periods, priority, claims, hierarchy rules, cycles, sync, the TSV data contract), look at how combu handled it, then write combupy's own code and tests:

- `Nando-Ferreira-Farias/combu` (public):
  - `sql/combu--0.1.0.sql`: the rules and the hierarchy reads.
  - `test/sql/registry.sql` with `test/expected/registry.out`: the expected results.
- `Nando-Ferreira-Farias/summary` (private), branch `feat/register_db`:
  - `docs/design/registry-operations.md`: the TSV data contract and the commands.
  - `src/summary/registry/`: sync, files, periods, queries.
  - `tests/fixtures/registry/`: the Biobío/Ñuble 2018 split, a good integration fixture.

Read them with `gh api 'repos/<owner>/<repo>/contents/<path>?ref=<branch>' --jq .content | base64 -d`.

## Tests

Integration tests need Docker. testcontainers starts a `timescale/timescaledb-ha` container, which provides PostgreSQL with TimescaleDB. Registry tests run against the same container.

`uv run pytest` runs on one worker per core (pytest-xdist), and each worker starts its own containers. Give every new fixture its own schema, database, port and path, so workers never share one. Pass `-n0` to run on one worker, such as under `pdb`.
