# ADR-001: PostgreSQL as the initial warehouse

## Status

Proposed (2026-09-28). The owner accepts it on review.

## Context

M1 needs a database for the `raw` layer, and M2 adds dbt models on top. Requirements that bear on
the choice ([requirements](../project/requirements.md)):

- **Invariants enforced by the database, not only in Python:** one current version per business key,
  CHECKs on value and status, and foreign keys from versions to runs ([ADR-003](003-revision-idempotency-strategy.md)).
- **Atomic runs:** a run's whole database effect commits or rolls back as one unit.
- **Concurrent writers are possible:** a rerun overlapping a scheduled run now, Airflow retries later (M3).
  Loads of one dataset must serialize.
- dbt Core and a lightweight BI tool (M5) must work with it. It runs locally in Docker, and a later
  move to Snowflake (M6) stays possible.

Evidence on volume (M1A/M1B, [psa.md](../data/sources/psa.md)): the scope is 3,640 cells per year, and
the whole database is tiny. Volume does not decide this.

## Options Considered

1. **PostgreSQL 17 (Docker Compose).**
   - Pros: partial unique indexes; CHECK and FK constraints; transactional DDL and DML;
     `pg_advisory_xact_lock` for per-dataset serialization; mature dbt adapter; standard BI support.
   - Cons: a server to run, and row storage (irrelevant at this volume).
2. **DuckDB (embedded file).**
   - Pros: zero server; excellent analytical SQL; dbt adapter exists.
   - Cons, per DuckDB's current docs:
     - Multi-process writing is supported only via a protocol "currently in beta". For production
       concurrent read-writes across processes, DuckDB recommends DuckLake with a *PostgreSQL* catalog.
     - The `CREATE INDEX` docs describe unique, compound, and expression indexes, with no partial
       (`WHERE`) form. So "one current version per key" would need a workaround, such as a separate
       current-state table.
3. **Snowflake now.** It costs money and needs cloud from day one. No requirement needs it before M6.
4. **SQLite.** Single writer, and no dbt adapter with first-class support.

## Decision

Use **PostgreSQL 17** as the initial warehouse, run locally via Docker Compose. Migrations are plain
numbered SQL files applied by `phcol migrate`.

## Consequences

- The revision invariant is a partial unique index, and a crash or bug cannot create two current versions.
- Per-dataset loads serialize with an advisory lock. A test forces two runs to overlap there.
- Local development needs Docker. CI uses a `postgres:17` service container.
- dbt SQL should avoid Postgres-only features where a portable form exists, to keep M6 open.

## Revisit When

- The Snowflake ADR (M6) is accepted.
- The project turns into single-user analytics only, with no concurrent loads (DuckDB becomes attractive).
- Volume grows to where columnar scans matter (not expected).

_Decision support: Jev was unavailable during M1A/M1B. No Jev-derived reasoning is used; this ADR rests on the cited evidence and project requirements._
