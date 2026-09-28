# Orchestration

**Status: PLANNED (M3). Nothing is configured in M0–M2.** Until M3, runs are triggered through the CLI.

## Why Airflow

- Scheduling with explicit data intervals maps directly onto `ingest(dataset, start, end)`.
- Retries, dependencies, catchup, and backfill triggering are built in.
- An industry-standard tool worth learning.

**Honest counterpoint:** a few monthly/daily datasets could run on cron or scheduled GitHub Actions.
Airflow's operational weight is justified here by the learning goal, not by load. Dagster is a
credible alternative with asset-based lineage. Record the choice in an ADR at M3 start.

## Design rules

```text
Airflow task  →  application function (e.g. ingest())  →  tested implementation
```

- DAG files describe **when** and **what order**. They hold no parsing, SQL, or validation.
- Tasks pass **parameters** (dataset, interval), never data.
- Each task is safe to retry because the functions it calls are [idempotent](idempotency.md).
- The same function must run identically from the CLI with no Airflow installed.

## To define when introduced

| Topic | Starting position |
|---|---|
| Schedules | Derived from each source's VERIFIED release cadence |
| Dependencies | ingest dataset → dbt build of affected models → dbt tests |
| Retries | Airflow retries cover infra or transient failures; the HTTP client already retries network errors, so avoid multiplying the two |
| Catchup | Enabled only where the DAG interval really maps to source periods |
| Backfills | `airflow dags backfill` over intervals → the M1 interface |
| Task isolation | Avoid heavy imports at DAG parse time; consider a separate environment for dbt |
| Failure behavior | Failed task stops downstream; the run is visible with context |
| Observability | Airflow logs + our run metadata table (see [observability](../engineering/observability.md)) |
