# PSA CPI Airflow failure and recovery

**Symptoms:** `psa_cpi_monthly` or one of its tasks is failed, up for retry, or stuck running.

**Impact:** dbt may be stale if ingestion failed. If ingestion succeeded and dbt failed, raw data is
committed but the marts may still reflect the previous build.

## Steps

1. Open the local Airflow UI at `http://127.0.0.1:<AIRFLOW_PORT>` (default `8080`, or the value in
   `.env`). In **DAGs**, open `psa_cpi_monthly`, choose the affected run in **Grid** view, select its
   task cell, and open **Logs**. The graph shows whether `build_dbt` was blocked by ingestion or
   failed after ingestion. Verify the task state, attempt number, and rendered Airflow IDs in its
   log. Airflow's [UI guide](https://airflow.apache.org/docs/apache-airflow/3.3.2/ui.html) documents task logs and
   clearing task instances.

   Check the local services:

   ```powershell
   docker compose -f docker-compose.yml -f docker-compose.object-storage.yml -f docker-compose.airflow.yml --profile airflow ps
   ```

   Verify PostgreSQL, AIStor, and `airflow-api-server` report healthy, with the scheduler and DAG
   processor running. The one-shot init services may show `Exited (0)`. The local Airflow runtime
   requires licensed AIStor; CI uses filesystem landing and does not need that license.

2. Look up recent application runs in HeidiSQL or `psql`:

   ```sql
   SELECT run_id, status, mode, requested_start, requested_end, resolved_years,
          versions_inserted, observations_unchanged, cells_quarantined,
          landing_uri, error_class, error_message, started_at, finished_at
   FROM raw.ingestion_run
   WHERE dataset = 'psa_cpi_2018_newgeo'
   ORDER BY started_at DESC
   LIMIT 15;
   ```

   The `airflow_ingestion_started` event logs `application_run_id` before each attempt and passes
   that UUID to `ingest()`. Match it directly to `raw.ingestion_run.run_id`, including on failure.
   Each Airflow retry has a different application UUID, and the downstream dbt task events carry
   the UUID of the successful ingestion they model. Airflow's run ID and the application's `run_id`
   are different identifiers. If the row is absent, check whether PostgreSQL was unavailable before
   T0 could be written; preserve the task log as evidence.

3. If `ingest_psa_cpi` is **up for retry**, let its configured single retry run after 15 minutes.
   If it is terminally failed, fix the cause before clearing it:

   - `source_blocked`: stop retries and follow [source schema change](source-schema-change.md).
   - `contract_violation`: compare the landed evidence with the source contract and follow the same
     runbook before another request.
   - `source_unavailable` or `source_rejected`: inspect the status and error details, confirm source
     availability or request configuration, and do not repeatedly clear the task. The HTTP client
     already has its own bounded retry policy.
   - Database or AIStor unavailable: restore the service, then determine whether the landing is
     complete before choosing a recovery path.
   - `landing_failed`, `storage_unavailable`, or an integrity/collision error: preserve landed
     evidence and follow [local object storage](object-storage.md) before retrying.
   - `invalid_request`: correct the range; do not retry the same invalid parameters.
   - `quarantine_threshold`: inspect `raw.quarantine` and the [data-quality rules](../data/quality.md)
     before deciding whether the input is acceptable.

   See the full [ingestion error classification](../pipelines/ingestion.md#error-classification)
   when the class is not listed above.

   After the cause is resolved, in the same **Grid** view select the failed `ingest_psa_cpi` task
   cell, choose **Clear**, and include downstream tasks in the confirmation dialog. This clears the
   blocked `build_dbt` task too, so it can run after ingestion succeeds. Verify the ingestion task
   returns to a runnable state, then the graph shows it succeeds before dbt starts. Clearing an
   ingestion task starts a new application run and may contact PSA again. Airflow's task clearing
   behavior is described in its
   [CLI reference](https://airflow.apache.org/docs/apache-airflow/3.3.2/cli-and-env-variables-ref.html#tasks-clear).

4. If `raw.ingestion_run.status` remains `running`, treat its outcome as **unknown**. T0 is written
   before network access; a failure to record the final state can leave the row this way. Do not edit
   the row or delete landed objects. Restore PostgreSQL, inspect the row and landing, then follow
   [source schema change or unknown run recovery](source-schema-change.md). A landing without a
   valid `manifest.json` is incomplete and must not be replayed.

   Failed attempts may have no `landing_uri` because that field commits with the successful raw
   load. For filesystem storage, search by the application UUID:

   ```powershell
   $runId = "<application-run-uuid>"
   Get-ChildItem data/landing/source=psa/dataset=psa_cpi_2018_newgeo -Directory -Recurse |
     Where-Object { $_.Name -eq "run=$runId" }
   ```

   For AIStor, browse bucket `phcol-raw` in the local Console and find the object prefix ending in
   `run=<application-run-uuid>`. A complete run prefix contains `manifest.json`; a partial prefix
   does not qualify for replay.

   For a complete, checksum-valid landing, replay its directory/URI (prefer the recorded
   `landing_uri` when available):

   ```powershell
   uv run --env-file .env phcol replay --run-uri "<complete-file-or-s3-uri>"
   ```

   Replay does not contact PSA and creates a new `mode=replay` run; it is for rebuilding, not
   rewinding. If no complete manifest exists, rerun ingestion after resolving the failure instead.

5. If `ingest_psa_cpi` succeeded but `build_dbt` failed, do not rerun ingestion just to rebuild
   marts. Let the task's single retry after five minutes finish. If it still fails, inspect the dbt
   error in the task log and resolve it. Then open that DAG run in **Grid** view, select only the
   failed `build_dbt` task cell, and choose **Clear**. Verify it returns to a runnable state and then
   succeeds. This reruns dbt only. Alternatively, run the documented local dbt command:

   ```powershell
   uv run --env-file .env dbt build --project-dir dbt --profiles-dir dbt --target dev
   ```

   Verify the cleared task succeeds, or that the local command exits with status 0.

6. Verify recovery: the Airflow tasks should be successful, and the latest relevant raw row should
   be `succeeded`. After dbt succeeds, inspect the target marts in HeidiSQL (default schema:
   `m2a_dev_marts`).

## Escalate / stop if

- `source_blocked`, contract changes, repeated failures, or missing/corrupt landing evidence remain;
  preserve evidence and stop reruns.
- A run is still `running` or its database outcome is unclear; do not manually update status.
- PostgreSQL or AIStor data appears incomplete. Preserve logs and manifests for investigation.
