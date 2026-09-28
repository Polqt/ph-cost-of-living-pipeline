# Architecture Decision Records

An ADR records a significant decision: its context, the options, what was chosen, and when to revisit it.
It exists so that future readers (and agents) don't relitigate settled choices or silently undo them.

## When to write one

Write an ADR when a decision is **hard to reverse, sets a pattern, or picks between credible alternatives**,
for example the warehouse, orchestrator, raw storage layout, or revision-handling strategy.

Don't write one for trivial or easily reversed choices (a library for date parsing, a variable name).

## Process

1. The agent or engineer drafts the ADR with status **Proposed**, following problem → constraints → options → trade-offs → recommendation.
2. The owner reviews. On agreement, the status becomes **Accepted**.
3. ADRs are never edited to change the decision. A new ADR supersedes the old one, and both link to each other.

## File naming

`docs/decisions/NNN-short-title.md`, numbered sequentially: `001-postgresql-initial-warehouse.md`.

## Template

```markdown
# ADR-NNN: Title

## Status

Proposed | Accepted | Superseded by ADR-XXX

## Context

What problem, what constraints, what is known (and what is unverified).

## Options Considered

1. Option — pros / cons
2. Option — pros / cons

## Decision

What we do, stated plainly.

## Consequences

What becomes easier, harder, or required as a result.

## Revisit When

Concrete triggers (e.g. "data volume exceeds X", "Snowflake ADR accepted").
```

## Recommended ADRs

Created when their milestone starts, not speculatively.

| # | Decision | Milestone |
|---|---|---|
| [001](001-postgresql-initial-warehouse.md) | PostgreSQL as initial warehouse (vs DuckDB), Proposed | M1 |
| [002](002-raw-landing-layout.md) | Raw preservation: landing zone layout and key naming (filesystem now, S3 API later), Proposed | M1 |
| [003](003-revision-idempotency-strategy.md) | Revision and idempotency strategy in `raw` (current-version compare), Proposed | M1 |
| [004](004-psa-cpi-dbt-materialization.md) | PSA CPI dbt materialization strategy (full rebuild), Proposed | M2A |
| 005 | BSP exchange-rate series selection | M2 |
| 006 | Orchestrator: Airflow vs Dagster vs scheduled CI | M3 |
| 007 | Parquet usage and conventions | M3 (only if a consumer exists) |
| 008 | Snowflake adoption | M6 |
| 009 | DOE feasibility / extraction approach | M4 |
