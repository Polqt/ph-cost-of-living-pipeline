# Architecture Overview

Status labels used across the docs:
**CURRENT** = exists in this repo · **PLANNED** = committed direction, not built ·
**EXPERIMENTAL** = learning lab, not part of the production path.

## Current architecture (M6A local BI; M4 cross-source work remains in progress)

The PSA CPI vertical slice runs from OpenSTAT through an immutable filesystem or configured S3-compatible
landing, contract validation and versioned PostgreSQL `raw` tables, then through dbt into analytics
marts. DOE NCR has an operator-triggered capture path that preserves official archive and PDF bytes,
loads parsed observations into its versioned raw table, and supports offline replay through the same
loader. DOE's NCR `COMMON PRICE` unit is documented as `PHP/liter`; its selection/calculation method
remains unknown and is not reinterpreted. Replay accepts a filesystem path or a `file://` / `s3://`
URI. Optional local Airflow orchestrates PSA CPI ingestion followed by dbt. Its independent CI job
runs the full DAG with mocked PSA responses, filesystem landing, and real PostgreSQL. The licensed
AIStor integration remains a separate optional CI job. Run health, storage outcomes, quarantine
evidence, and dbt freshness are visible through structured application/Airflow logs, read-only
PostgreSQL queries, and dbt output; there is no external monitoring or alerting service. See the
[pipeline overview](../pipelines/overview.md),
[orchestration design](../pipelines/orchestration.md), and
[operations runbook](../runbooks/operations.md).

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
    P --> L[(Landing zone<br/>filesystem + S3-compatible AIStor M3A → AWS S3 M6)]
    V --> WR[(Warehouse raw schema<br/>PostgreSQL M1 → Snowflake? M6)]
    V -. invalid .-> Q[(Quarantine)]
      WR --> DBT[dbt staging → intermediate → marts<br/>CURRENT M2A]
    DBT --> BI[Evidence Core<br/>CURRENT local M6A]
    AF[Airflow - CURRENT for PSA; BSP gated] -.triggers.-> X
    AF -.triggers.-> DBT
    L -.-> LAB[Spark / Databricks / Delta<br/>EXPERIMENTAL M7]
```

## Components and responsibilities

| Component | Responsibility | Not responsible for | Status |
|---|---|---|---|
| Python ingestion | Extract, preserve raw payload, validate contract, load `raw`, record run metadata | Business logic, joins, analytics | CURRENT (PSA CPI; filesystem/S3-compatible backend selection) |
| Landing zone | Immutable raw payloads with a stable key layout | Querying | CURRENT (filesystem and S3-compatible AIStor; local integration verified) |
| PostgreSQL | Warehouse: `raw` tables, dbt-built schemas, uniqueness constraints | Storing raw bytes long-term | CURRENT (local; `raw` schema + migrations) |
| dbt | All SQL transformation and SQL-level tests from `raw` to marts | Extraction, scheduling | CURRENT (M2A) |
| Airflow | PSA CPI scheduling, dependencies, bounded retries, manual range triggering | Transformation logic, BSP before its ingestion boundary exists | CURRENT (optional local M3B runtime) |
| Evidence Core | Local read-only PSA and DOE analysis on marts | Anything upstream of marts; cross-source joins | CURRENT (local M6A; loopback + Basic Auth) |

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
