# Architecture Overview

Status labels used across the docs:
**CURRENT** = exists in this repo · **PLANNED** = committed direction, not built ·
**EXPERIMENTAL** = learning lab, not part of the production path.

## Current architecture (M1B)

The PSA CPI vertical slice runs from OpenSTAT through filesystem landing and contract validation into
versioned PostgreSQL `raw` tables. `phcol replay` rebuilds `raw` from a verified landing. See the
[pipeline overview](../pipelines/overview.md) and [local development runbook](../runbooks/local-development.md).

## Target architecture

```mermaid
flowchart LR
    subgraph Sources
      PSA[PSA]; BSP[BSP]; DOE[DOE]
    end
    subgraph Ingestion [Python ingestion - PLANNED M1]
      X[extract] --> P[preserve raw] --> V[validate contract]
    end
    PSA & BSP & DOE --> X
    P --> L[(Landing zone<br/>FS M1 → MinIO M3 → S3 M6)]
    V --> WR[(Warehouse raw schema<br/>PostgreSQL M1 → Snowflake? M6)]
    V -. invalid .-> Q[(Quarantine)]
    WR --> DBT[dbt staging → intermediate → marts<br/>PLANNED M2]
    DBT --> BI[Metabase<br/>PLANNED M5]
    AF[Airflow - PLANNED M3] -.triggers.-> X
    AF -.triggers.-> DBT
    L -.-> LAB[Spark / Databricks / Delta<br/>EXPERIMENTAL M7]
```

## Components and responsibilities

| Component | Responsibility | Not responsible for | Status |
|---|---|---|---|
| Python ingestion | Extract, preserve raw payload, validate contract, load `raw`, record run metadata | Business logic, joins, analytics | CURRENT (PSA CPI M1B) |
| Landing zone | Immutable raw payloads with a stable key layout | Querying | CURRENT (filesystem M1; MinIO M3 → S3 M6 planned) |
| PostgreSQL | Warehouse: `raw` tables, dbt-built schemas, uniqueness constraints | Storing raw bytes long-term | CURRENT (local; `raw` schema + migrations) |
| dbt | All SQL transformation and SQL-level tests from `raw` to marts | Extraction, scheduling | PLANNED (M2) |
| Airflow | Scheduling, dependencies, retries, backfill triggering | Transformation logic | PLANNED (M3) |
| Metabase | Read-only analysis on marts | Anything upstream of marts | PLANNED (M5) |

Pipeline-level responsibilities are split further in [pipelines/overview](../pipelines/overview.md).

## Boundaries

1. **Source boundary.** Everything from outside is untrusted until validated against its [contract](../data/contracts.md).
2. **Raw boundary.** Raw payloads are write-once. Nothing downstream mutates them.
3. **Warehouse boundary.** Python writes only to the `raw` schema. dbt owns every schema after it.
4. **Consumption boundary.** BI and analysts read marts only.

## Principles

- **Raw is sacred.** Keep the original bytes so any load can be replayed without re-calling the source.
- **One way in.** Incremental runs, backfills, and reruns share one code path parameterized by period.
- **Fail loudly, never silently.** Bad data fails the run or is quarantined with a reason.
- **Constraints in the database.** Uniqueness is enforced by PostgreSQL, not only by application code.
- **Orchestrator is thin.** Airflow calls tested functions. It never contains them.
- **Earn every component.** A technology enters when a milestone needs it. See [technology](technology.md).

## Known architectural tensions

- **Raw fidelity vs Parquet.** The original diagram puts Parquet right after raw storage. Converting to Parquet is a transformation, so the raw layer must keep source bytes (JSON/CSV/XLSX/PDF as received). Parquet, if used, is a derived artifact. See [technology](technology.md#parquet).
- **Two warehouses.** PostgreSQL now and Snowflake later means dbt SQL should avoid Postgres-only features where a portable equivalent exists. Do not fight Postgres to make that happen.
- **Data volume is small.** Monthly CPI and daily FX are thousands to low millions of rows. Nothing in the production path needs distributed compute. Spark stays a lab.
