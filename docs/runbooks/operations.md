# Pipeline operations and health checks

Use this runbook to locate the failing layer and choose a safe recovery path for the PSA CPI
pipeline. It uses only the project `phcol` database and the local Airflow/AIStor services. The Airflow
metadata database is separate; inspect schedule and task state in the Airflow UI and task logs, not
through Airflow's private metadata tables.

## 1. Check local services and Airflow

For the local Compose stack, inspect service health:

```powershell
docker compose -f docker-compose.yml -f docker-compose.object-storage.yml -f docker-compose.airflow.yml --profile airflow ps
```

Open the Airflow UI at `http://127.0.0.1:<AIRFLOW_PORT>` (default `8080`). In `psa_cpi_monthly`, check
the DAG run and task state, try number, and task logs. Airflow is authoritative for schedule and task
state. This local stack has no external monitor: a stopped Docker host, scheduler, or Airflow web
service cannot notify you while it is unavailable.

## 2. Correlate Airflow to the application run

The ingestion task logs `application_run_id` before calling the application. Match it exactly to
`raw.ingestion_run.run_id`; Airflow's DAG run ID is a separate identifier. Each retry has a new
application UUID. The downstream dbt task logs the UUID of the successful ingestion it follows. If
PostgreSQL was unavailable before T0, the Airflow log may have an application ID with no database row.

## 3. Inspect application health in HeidiSQL or psql

Connect to the `phcol` database, then run these read-only queries. They use explicit columns and are
also suitable for copying into HeidiSQL's query tab.

### Latest success, latest failure, and stale unknown runs

The stale threshold is 120 minutes: the 60-minute ingest timeout plus a 60-minute grace. A stale
`running` row means **needs investigation**; it is not a failure classification. CLI runs have no Airflow timeout, so this is an operator signal only.

```sql
-- operation: run_health
(SELECT 'latest_success' AS signal,
       run_id, dataset, status, mode, started_at, finished_at,
       clock_timestamp() - started_at AS elapsed,
       requests_made, cells_received, versions_inserted, versions_superseded,
       observations_unchanged, cells_quarantined, landing_uri, error_class
FROM raw.ingestion_run
WHERE status = 'succeeded'
  AND mode = 'ingest'
  AND dataset = 'psa_cpi_2018_newgeo'
ORDER BY finished_at DESC
LIMIT 1)
UNION ALL
(SELECT 'latest_failure' AS signal,
       run_id, dataset, status, mode, started_at, finished_at,
       clock_timestamp() - started_at AS elapsed,
       requests_made, cells_received, versions_inserted, versions_superseded,
       observations_unchanged, cells_quarantined, landing_uri, error_class
FROM raw.ingestion_run
WHERE status = 'failed'
ORDER BY finished_at DESC
LIMIT 1)
UNION ALL
(SELECT 'stale_running' AS signal,
       run_id, dataset, status, mode, started_at, finished_at,
       clock_timestamp() - started_at AS elapsed,
       requests_made, cells_received, versions_inserted, versions_superseded,
       observations_unchanged, cells_quarantined, landing_uri, error_class
FROM raw.ingestion_run
WHERE status = 'running'
  AND started_at < clock_timestamp() - INTERVAL '120 minutes')
ORDER BY signal, started_at;
```

### Recent run metrics and errors

```sql
-- operation: recent_runs
SELECT run_id, dataset, mode, status, started_at, finished_at,
       requested_start, requested_end, resolved_years,
       requests_made, cells_received, versions_inserted, versions_superseded,
       observations_unchanged, cells_quarantined, source_table_updated,
       landing_uri, error_class, error_message
FROM raw.ingestion_run
ORDER BY started_at DESC
LIMIT 50;
```

## 4. Review quarantine and source evidence

Quarantine rows are committed with accepted data for isolated bad cells. A `quarantine_threshold`
failure rolls back the load transaction, so quarantine rows may be absent; in that case use the
failed run's `error_class` and `error_message` for per-rule counts.

### Quarantine counts by run and rule

```sql
-- operation: quarantine_summary
SELECT run_id, rule, reason, COUNT(*) AS quarantined_cells
FROM raw.quarantine
GROUP BY run_id, rule, reason
ORDER BY MAX(created_at) DESC, run_id, rule, reason;
```

### Quarantined cell detail

```sql
-- operation: quarantine_cells
SELECT run_id, rule, source_table_id, geography_name, commodity_code,
       ref_year, ref_period, reason, file_name, raw_record, created_at
FROM raw.quarantine
ORDER BY created_at DESC
LIMIT 100;
```

### Landed payload URI, checksum, and size

PostgreSQL records payload metadata for committed runs; the immutable object and manifest remain the
raw evidence. The URI is a locator, not proof that the object is still available or checksum-valid.

```sql
-- operation: storage_evidence
SELECT r.run_id, r.status, r.dataset, r.landing_uri,
       p.file_name, p.kind, p.uri, p.sha256, p.size_bytes, p.fetched_at
FROM raw.ingestion_run AS r
JOIN raw.source_payload AS p USING (run_id)
ORDER BY r.started_at DESC, p.file_name
LIMIT 200;
```

### Current and superseded versions for revised observations

This query shows all versions only for business keys with multiple versions. A null
`superseded_by_run_id` marks the current accepted version.

```sql
-- operation: observation_revisions
WITH revised_keys AS (
    SELECT source_table_id, geography_name, commodity_code, ref_year, ref_period
    FROM raw.psa_cpi_observation_version
    GROUP BY source_table_id, geography_name, commodity_code, ref_year, ref_period
    HAVING COUNT(*) > 1
)
SELECT v.source_table_id, v.geography_name, v.commodity_code,
       v.ref_year, v.ref_period, v.value, v.value_status,
       v.first_seen_run_id, v.last_seen_run_id, v.superseded_by_run_id
FROM raw.psa_cpi_observation_version AS v
JOIN revised_keys AS k USING (source_table_id, geography_name, commodity_code, ref_year, ref_period)
JOIN raw.ingestion_run AS first_seen ON first_seen.run_id = v.first_seen_run_id
ORDER BY v.source_table_id, v.geography_name, v.commodity_code,
         v.ref_year, v.ref_period, first_seen.started_at;
```

## 5. Check dbt freshness and mart build

Source freshness measures time since the latest successful PSA `ingest` run's `finished_at`. It does
not show whether PSA released a new revision on schedule. Starting thresholds are configurable
defaults: 45 days warns and 75 days errors. Adjust them only when observed release timing supports a
change; set them in the shell or ignored `.env`:

```powershell
$env:DBT_PSA_CPI_FRESHNESS_WARN_DAYS = "45"
$env:DBT_PSA_CPI_FRESHNESS_ERROR_DAYS = "75"
uv run --env-file .env dbt source freshness --project-dir dbt --profiles-dir dbt --target dev
```

The command output and `dbt/target/sources.json` are diagnostic results, not a second persistent run
registry. A failed `dbt build` fails the Airflow task/DAG; inspect its task log for the test or SQL
error. If ingestion succeeded, raw is committed and marts may still reflect the prior successful
build. Fix the dbt failure and clear/re-run only `build_dbt`, or run locally:

```powershell
uv run --env-file .env dbt build --project-dir dbt --profiles-dir dbt --target dev
```

Do not repeat ingestion solely to rebuild marts.

## 6. Choose a recovery path

- **Airflow or ingestion failed:** inspect task logs, correlate the application UUID, and follow
  [pipeline failure and recovery](pipeline-failure.md). For source contract changes or unknown
  outcomes, use [source schema change](source-schema-change.md).
- **Run is stale `running`:** compare its start time with Airflow task state, PostgreSQL availability,
  and the exact landing prefix. Do not change its status. Inspect the manifest and verify payload
  checksums before considering replay. Never replay a missing, incomplete, or corrupt manifest.
- **Storage unavailable or integrity failure:** follow [local object storage](object-storage.md).
- **Ingestion succeeded but dbt failed:** repair and rerun dbt only; verify the Airflow dbt task or
  local `dbt build` succeeds.
- **A date range needs a safe backfill or replay:** use [backfill](backfill.md).
- **Freshness is warning/error:** confirm the latest successful ingest timestamp and run state,
  then check PSA availability and the observed source update stamp. Freshness alone is not a PSA SLA.

No runbook step automatically marks a stale run failed, deletes raw objects, or replays a partial
landing.

## DOE NCR ingestion and replay

Apply pending schema migrations before the first load:

```powershell
uv run --env-file .env phcol migrate
```

Capture a month with the live official DOE archive (local operator action):

```powershell
uv run --env-file .env phcol ingest --dataset doe_ncr_retail_pump_prices --month 2026-08
```

For a bounded backfill, use inclusive whole-month bounds. DOE selects actual report links whose
stated intervals overlap the range and records uncovered calendar intervals in each manifest:

```powershell
uv run --env-file .env phcol ingest --dataset doe_ncr_retail_pump_prices --start 2026-07 --end 2026-09
```

Use the local `commands/heidisql/14-doe-operator-verification.sql` query in HeidiSQL to inspect
ingest/replay runs, immutable payload evidence, current observations,
revision history, and quarantine rows associated with DOE runs. It is read-only and can return empty
results before the first DOE load. DOE's approved `#N/A` and blank tokens become
`not_available` observations; they are not quarantine records. Unsupported report structure or
invalid source evidence fails the run, and its error is visible on `raw.ingestion_run`.

```sql
SELECT run_id, status, mode, requested_start, requested_end, requests_made,
       landing_uri, error_class, error_message
FROM raw.ingestion_run
WHERE dataset = 'doe_ncr_retail_pump_prices'
ORDER BY started_at DESC
LIMIT 20;

SELECT r.run_id, r.landing_uri, p.file_name, p.kind, p.uri, p.sha256, p.size_bytes
FROM raw.ingestion_run AS r
JOIN raw.source_payload AS p USING (run_id)
WHERE r.dataset = 'doe_ncr_retail_pump_prices'
ORDER BY r.started_at DESC, p.file_name
LIMIT 100;
```

Replay the `landing_uri` from a succeeded capture without calling DOE:

```powershell
uv run --env-file .env phcol replay --dataset doe_ncr_retail_pump_prices --run-uri "<landing_uri>"
```

Replay validates the manifest, object sizes and checksums, archive links, and parsed periods before
loading observations. It uses the same version loader as ingestion. A landing older than a newer
successful DOE load is refused to prevent rewinding; when restoring an empty database, replay runs
oldest-first. For missing/corrupt storage, parser failures, or run-state recovery, follow
[offline replay](backfill.md#doe-ncr-offline-replay), [object storage](object-storage.md), and
[pipeline failure recovery](pipeline-failure.md).

Compare successful ingest payloads for report PDFs whose bytes changed at the same archive link.
This detects document-byte changes only; it does not identify changed numeric observations. Replay
runs are excluded from the comparison:

```sql
WITH report_hashes AS (
    SELECT r.run_id,
           r.started_at,
           p.file_name,
           p.sha256,
           lag(r.run_id) OVER link_history AS previous_run_id,
           lag(p.sha256) OVER link_history AS previous_sha256
    FROM raw.ingestion_run AS r
    JOIN raw.source_payload AS p USING (run_id)
    WHERE r.dataset = 'doe_ncr_retail_pump_prices'
      AND r.mode = 'ingest'
      AND r.status = 'succeeded'
      AND p.kind = 'data'
      AND p.file_name ~ '^report-[0-9a-f]{16}\.pdf$'
    WINDOW link_history AS (
        PARTITION BY p.file_name
        ORDER BY r.started_at, r.run_id
    )
)
SELECT run_id, started_at, file_name, previous_run_id, previous_sha256, sha256
FROM report_hashes
WHERE previous_sha256 IS NOT NULL
  AND sha256 <> previous_sha256
ORDER BY started_at, file_name;
```

DOE capture records immutable archive/PDF evidence and versioned observations. The unit is
`PHP/liter`; the calculation/selection method behind `COMMON PRICE` remains unknown and the value is
not recomputed. Capture summaries report PDF count/bytes, sequential request duration, and available ETag/
Last-Modified headers. They are per-run observations; do not infer a routine reconciliation schedule
or a latest-report-only watermark yet. CI uses mocked HTTP responses and does not contact DOE.
