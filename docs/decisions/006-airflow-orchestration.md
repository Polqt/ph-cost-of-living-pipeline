# ADR-006: Airflow for local PSA CPI orchestration

## Status

Accepted

The owner approved these decisions with the M3B ticket plan: the monthly schedule, one retry for
ingestion and dbt, LocalExecutor, and the BSP-ingestion prerequisite for BSP orchestration.

Note (2026-09-30): the ingestion timeout is now 60 minutes, not 45, so it exceeds worst-case PSA
HTTP retries (about 50 minutes per year of scope). The stale-run threshold is 120 minutes.

## Context

The PSA CPI application already owns extraction, raw landing, validation, versioned PostgreSQL
loading, and replay. dbt owns analytics transformations. M3B needs a scheduled run with a strict
ingest-before-dbt dependency while preserving these existing boundaries. This is a small, single-node
learning project; it has no production orchestration deployment requirement. The repository currently
has a PSA CPI application boundary but no BSP ingestion boundary.

## Options Considered

1. **Apache Airflow** — provides visible DAG/task state, scheduling, dependencies, bounded retries,
   and manual triggering. It adds runtime and metadata-database operations, even for a small pipeline.
2. **Dagster** — offers a credible orchestration and asset model, but would add another ecosystem and
   no necessary capability for the current two-task flow.
3. **Scheduled CI or cron** — lighter to operate, but provides less of the orchestration behavior
   this milestone is intended to learn and demonstrate.

## Decision

Use Apache Airflow 3.3.2 with LocalExecutor in an optional local Docker Compose profile. Store
Airflow metadata in a separate `airflow` database on the existing PostgreSQL service. Keep the
Airflow UI bound to loopback. DAG tasks call the existing PSA ingestion adapter and dbt CLI; domain
logic stays in the application and dbt project.

Schedule the PSA CPI current snapshot on the 10th of each month at 02:00 `Asia/Manila`, with
`catchup=False` and `max_active_runs=1`. Ingestion has one retry after 15 minutes and a 45-minute
timeout. dbt has one retry after 5 minutes and a 30-minute timeout. A manual single DAG run may pass
optional `start` and `end` bounds to the existing whole-year application range behavior. Airflow
schedule backfill is not the supported data backfill mechanism because it would repeatedly fetch
current PSA state for old schedule intervals.

Orchestrate PSA only until a real BSP ingestion boundary and its contract/recovery behavior exist.
No placeholder BSP DAG or external alerting integration is introduced. CI builds this pinned
Airflow runtime, uses real PostgreSQL for metadata and project tests, and runs the DAG against mocked
PSA responses and filesystem landing without an AIStor license.

## Consequences

- Operators use Airflow for the PSA schedule, single manual ranges, task visibility, and retries.
- A terminal ingest failure blocks dbt; a terminal dbt failure leaves committed raw data available
  for a dbt-only rebuild.
- Airflow attempts and application ingestion runs have separate identifiers. Successful ingestion
  logs the application `run_id`; failed attempts are correlated with raw run metadata by dataset,
  requested range, and task-attempt time.
- Local development requires the optional Airflow services and licensed AIStor configuration.
  CI's Airflow scenario intentionally uses filesystem landing and does not depend on AIStor.
- This decision does not establish a production Airflow deployment, external alerting, or BSP
  orchestration.

## Revisit When

- BSP ingestion is implemented and ready for orchestration; add its schedule and behavior as a
  separately tested extension.
- The project selects a real hosted execution environment or needs operational alert delivery.
- The single-node runtime or LocalExecutor no longer meets an agreed operational requirement.
- Observed PSA release timing shows the 10th at 02:00 Manila time is consistently unsuitable.
