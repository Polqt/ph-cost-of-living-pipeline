# Orchestration

**Status: CURRENT for PSA CPI.** The optional local Airflow runtime schedules one PSA CPI ingestion
followed by the existing dbt build. BSP orchestration remains gated on a real BSP ingestion
application boundary; there is no placeholder BSP DAG. See [ADR-006](../decisions/006-airflow-orchestration.md)
for the orchestration decision and [roadmap](../project/roadmap.md#m3-object-storage-then-orchestration)
for milestone status.

## Pipeline

```text
monthly schedule or one manual trigger
                  ↓
       ingest_psa_cpi (existing ingest())
                  ↓ success only
       build_dbt (existing dbt build)
```

The DAG declares schedule, parameters, task order, retries, and timeouts. Extraction, parsing,
validation, landing, database loading, and SQL transformations remain in their existing application
and dbt boundaries.

## Schedule and manual runs

- `psa_cpi_monthly` runs on the 10th of each month at 02:00 `Asia/Manila` when unpaused.
- Scheduled runs fetch a full current PSA snapshot, so they can observe newly published periods and
  revisions to earlier periods.
- `catchup=False`; a missed schedule does not create runs that pretend to fetch historical source
  states. `max_active_runs=1` serializes scheduled and manually triggered runs.
- For a manual range, trigger one ordinary DAG run and pass optional `start` and `end` parameters in
  `YYYY-MM` form. The existing application validates bounds and expands them to whole years because
  the PSA query cannot filter individual months.
- Do not use Airflow's scheduler backfill for this DAG. It creates runs for old schedule intervals;
  every ingest task would still retrieve today's PSA state. Use a single manual trigger for an
  application date range. Airflow distinguishes schedule backfills from a single manually triggered
  run in its [backfill documentation](https://airflow.apache.org/docs/apache-airflow/3.3.2/core-concepts/backfill.html).
- A manual ingest contacts PSA. It does not recreate what PSA published on the requested historical
  dates. See the [backfill runbook](../runbooks/backfill.md).

## Retries and failure behavior

| Task | Retries | Delay | Timeout | Behavior |
|---|---:|---:|---:|---|
| `ingest_psa_cpi` | 1 | 15 minutes | 60 minutes (worst-case PSA retries are ~50 minutes per year of scope) | A retry calls the same application ingest boundary and may make another PSA request. Each attempt has its own application `run_id`. |
| `build_dbt` | 1 | 5 minutes | 30 minutes | A retry rebuilds from committed raw data; it does not repeat ingestion. |

A failed ingestion prevents dbt from running. A terminal dbt failure marks the DAG run failed while
leaving the successful raw ingestion intact. Retries do not swallow errors. Application reruns remain
safe under PostgreSQL versioning and immutable per-run landing semantics. For task clearing, stuck
application runs, replay, and dbt-only recovery, follow the [pipeline-failure runbook](../runbooks/pipeline-failure.md).

## Observability

Airflow shows DAG run state, task state, attempt count, timing, and task logs. Task log events include
`airflow_dag_id`, `airflow_run_id`, `airflow_task_id`, and `airflow_try_number`. Before each
ingestion attempt, `airflow_ingestion_started` also logs an `application_run_id`; the adapter passes
that UUID to the existing application boundary, which uses it for `raw.ingestion_run`. Each retry
gets a new application UUID. The success and failure events repeat the UUID. TaskFlow passes the
successful ingestion UUID to `build_dbt`; its start, failure, and success events identify the raw
snapshot being modeled. Use the ID to query the exact raw run even when ingestion fails after T0.
If T0 could not be written because PostgreSQL was unavailable, the task log still identifies the
attempted UUID, but no raw row may exist. The raw row remains authoritative for application status,
counts, errors, and landing URI.

CI (`tests/support/airflow_dag_run.py`, run with `dag.test()` in the pinned Airflow image) asserts
this correlation from the captured events and the raw row. It also covers a real Airflow retry
(first attempt `source_rejected`, second succeeds) and a real failing dbt test that fails `build_dbt`.

No external alerting or production Airflow deployment is configured. Local Airflow runs only in the
optional Docker Compose profile and is bound to loopback. See the [local development runbook](../runbooks/local-development.md).

## BSP gate

The current repository has no BSP ingestion application boundary. Add a BSP DAG only after BSP
ingestion, its source contract, and its run/replay semantics have been implemented and reviewed.
Until then, PSA orchestration is the only M3B pipeline in scope.
