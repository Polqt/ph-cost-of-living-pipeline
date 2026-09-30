---
name: postgres-data-engineering
description: "Design, implement, or review PostgreSQL schemas, SQL, migrations, transactions, indexes, bulk loads, and database operations for data systems."
---

# PostgreSQL data engineering

Use PostgreSQL constraints and transactions to protect data integrity; keep the smallest schema and SQL that meets the data contract.

## Workflow

1. Read `AGENTS.md`, `docs/architecture/layers.md`, `docs/engineering/sql-dbt.md`, `docs/engineering/security.md`, and relevant ingestion, idempotency, and testing docs.
2. Inspect current migrations, schema, queries, callers, database settings, and PostgreSQL tests before changing behavior.
3. State the row grain and key for each table. Enforce uniqueness, nullability, and valid state transitions in PostgreSQL when those invariants must hold under concurrent writers.
4. Keep migrations numbered, forward-only, and transactional according to the repository's migration pattern. Do not rewrite applied migrations; propose an ADR before significant architecture changes.
5. Use bound parameters for values. Use bulk operations such as `COPY` when they simplify or materially improve large loads. Keep related writes and run status in one transaction when atomicity is required.
6. Design indexes from actual query predicates and constraints. Measure before adding tuning complexity; use `EXPLAIN (ANALYZE, BUFFERS)` only on safe representative data.
7. Test migrations on an empty schema and as a no-op when rerun. Test constraints, rollback, concurrency, and idempotency against real PostgreSQL where applicable.
8. Never expose credentials in SQL logs, exceptions, or diagnostics. Keep destructive maintenance scoped and explicit.

## Done

The database enforces the required invariants, migrations are repeatable, transactions match the failure contract, and relevant PostgreSQL integration tests pass. For review-only requests, make no changes and report evidence-backed findings.
