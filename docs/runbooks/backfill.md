# PSA CPI backfill through Airflow

**Symptoms:** selected historical CPI years need an initial load, reload, or source revision refresh.

**Impact:** a backfill makes a current PSA request for the selected years. It cannot restore what PSA
published at a past point in time.

## Steps

1. Check the local Airflow, PostgreSQL, and AIStor services:

   ```powershell
   docker compose -f docker-compose.yml -f docker-compose.object-storage.yml -f docker-compose.airflow.yml --profile airflow ps
   ```

   Verify PostgreSQL, AIStor, and `airflow-api-server` report healthy, with the scheduler and DAG
   processor running. The one-shot init services may show `Exited (0)`. Open the local Airflow UI at
   `http://127.0.0.1:<AIRFLOW_PORT>` (default `8080`). The run is serialized with other DAG runs
   (`max_active_runs=1`), so wait for an active run to finish.

2. In the Airflow UI's **DAGs** list, open `psa_cpi_monthly` and choose **Trigger** for a single
   DAG run. Do not choose Airflow's **Backfill** action or create schedule runs over historical
   dates. Enter optional bounds as `YYYY-MM` in the run configuration, for example:

   ```json
   {"start":"2026-02","end":"2026-04"}
   ```

   Bounds are inclusive inputs to the existing application validator. PSA CPI queries select whole
   years, not individual months, so this example resolves to calendar year 2026. Leave both values
   empty for a full current snapshot. Airflow's schedule backfill creates runs for historical
   schedule intervals; it would still fetch current PSA values for each run. See the official
   [Airflow backfill guide](https://airflow.apache.org/docs/apache-airflow/3.3.2/core-concepts/backfill.html).

   Verify the new run appears in the DAG's run list as a manual run before proceeding.

3. Open the run in **Grid** view and inspect the `ingest_psa_cpi` and `build_dbt` task logs.
   `ingest_psa_cpi` contacts PSA and stores a new raw run; `build_dbt` runs only after ingestion
   succeeds. Do not trigger parallel range runs; the DAG allows one active run at a time. A manual
   range is not a replay and does not reconstruct a historical source publication snapshot. Verify
   both tasks show success before treating the backfill as complete.

4. Verify the application run in PostgreSQL:

   ```sql
   SELECT run_id, status, mode, requested_start, requested_end, resolved_years,
          requests_made, cells_received, versions_inserted, versions_superseded,
          observations_unchanged, cells_quarantined, landing_uri,
          started_at, finished_at
   FROM raw.ingestion_run
   WHERE dataset = 'psa_cpi_2018_newgeo'
   ORDER BY started_at DESC
   LIMIT 10;
   ```

   Check that the expected request bounds and resolved years are recorded, and `status` is
   `succeeded`. Review quarantine counts before treating the full request as accepted. Each attempt's
   `airflow_ingestion_started` event logs `application_run_id` at task start; that UUID matches `run_id`.

5. Confirm `build_dbt` succeeded, then inspect the target mart, for example:

   ```sql
   SELECT ref_year, ref_period, geography_name, commodity_name, cpi_value,
          value_status, yoy_inflation_pct
   FROM m2a_dev_marts.fct_cpi_monthly
   ORDER BY month_start_date DESC
   LIMIT 25;
   ```

   Use the schema prefix configured by `DBT_SCHEMA` if it is not `m2a_dev`. For dbt-only recovery
   or a failed run, follow [pipeline failure and recovery](pipeline-failure.md).

## Replay instead of refetching

If the original ingestion produced a complete, checksum-valid landing and the goal is to rebuild raw
from those bytes without contacting PSA, use the replay command with the landing URI:

```powershell
uv run --env-file .env phcol replay --run-uri "<complete-file-or-s3-uri>"
```

Use the URI from `raw.ingestion_run.landing_uri` for successful loads. Replay makes a new
`mode=replay` run and does not rewind newer observations. Do not replay an incomplete landing; use
the [failure runbook](pipeline-failure.md) to inspect and recover it.

## DOE NCR offline replay

Find a successful DOE ingest and copy its complete landing URI:

```sql
SELECT run_id, started_at, landing_uri
FROM raw.ingestion_run
WHERE dataset = 'doe_ncr_retail_pump_prices'
  AND mode = 'ingest'
  AND status = 'succeeded'
ORDER BY started_at DESC
LIMIT 10;
```

Replay that immutable landing without contacting DOE:

```powershell
uv run --env-file .env phcol replay --dataset doe_ncr_retail_pump_prices --run-uri "<landing_uri>"
```

The command supports filesystem and configured S3-compatible (`s3://`) landings. It verifies the
manifest, archive-to-PDF mapping, report periods, sizes, and SHA-256 hashes, then uses the same DOE
parser and transactional version loader as ingestion. An unchanged replay updates `last_seen_run_id`
without creating a new observation version. A landing older than a newer successful DOE load fails
with `invalid_request`; when rebuilding an empty database, replay ingests oldest-first. Inspect the
replay status, parent run, and payload/version activity with HeidiSQL query
`13-doe-replay-lineage.sql`.

## Escalate / stop if

- Bounds are invalid or outside the supported PSA scope; correct them before retrying.
- The run is failed, remains `running`, or contains unexpected quarantine. Follow
  [pipeline failure and recovery](pipeline-failure.md).
- PSA is unavailable or blocked; do not repeatedly trigger runs. Preserve the task logs and follow
  [source schema change](source-schema-change.md) when the contract or source response has changed.
