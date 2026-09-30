# Observability

Goal: when a run fails or data looks wrong, an engineer can tell **what ran, on what, with what result**
without adding print statements.

## Run metadata (persisted)

Each ingestion run is one row in `raw.ingestion_run` (migration `002`). Lifecycle (M1B spec,
"Transaction boundaries"):

- **T0**: inserted as `running` in its own autocommit *before* any network call, so a crashed or
  killed run stays visible (a `running` row that never finishes = outcome unknown, rerun).
- **T1**: set to `succeeded` with its counts **in the same transaction as its data**. The load
  refuses to commit unless exactly one `running` row was marked.
- **T2**: set to `failed` with `error_class`/`error_message` on a separate connection after rollback.

| Column | |
|---|---|
| `run_id` | UUID, generated once per run |
| `dataset`, `mode` (`ingest`/`replay`), `replay_of_run_id` | Identity (source is implied by dataset) |
| `requested_start`, `requested_end`, `resolved_years` | Parameters and whole-year expansion |
| `started_at`, `finished_at` | UTC; duration = difference (also logged as `run_finished.duration_s`) |
| `status` | `running` / `succeeded` / `failed` |
| `requests_made`, `cells_received`, `versions_inserted`, `versions_superseded`, `observations_unchanged`, `cells_quarantined` | Counts. Received = inserted + superseded-and-replaced + unchanged + quarantined |
| `source_table_updated` | Source table's `updated` stamp at extraction (release correlation) |
| `landing_uri` | Link to the landed run folder (evidence) |
| `error_class`, `error_message` | On failure (see [ingestion](../pipelines/ingestion.md#error-classification)) |

The latest loaded period (watermark) is derived from `raw` when needed, not stored per run.

This table is the basis for freshness checks and future dashboards and alerts.

## Logging

- Structured (key=value or JSON), one logger per module, to stdout.
- Application log lines in a run carry `run_id`, `dataset`. For Airflow ingestion, the
  `airflow_ingestion_started` task event records that same application UUID together with Airflow
  DAG/run/task/attempt identifiers before calling the ingestion boundary. Each task retry has its
  own application run ID; failure and success events retain it. TaskFlow passes the successful ID
  to dbt, whose task events identify the raw run being modeled. The ingestion ID remains available
  in Airflow logs if the raw T0 row cannot be written.
- Raw landing emits `raw_storage_completed` after the manifest and listed objects pass verification,
  and `raw_storage_failed` for classified landing/storage failures. Both carry `run_id`, `dataset`,
  backend, stage, storage duration, and known object/byte counts; failures also carry the canonical
  application `error_class`. Counts include successfully written objects and the manifest. These
  events omit object URIs, payload contents, credentials, and exception messages.
- Reading a landing back for load or replay emits the same two events with `stage="read"`,
  `object_count` (including the manifest) and `payload_bytes_read`, once per run.
- Log **events**, not function entry/exit: request sent/failed/retried, payload preserved, validation summary, load committed, run finished.
- Log levels: `INFO` milestones, `WARNING` unexpected but handled (unknown field, retry), `ERROR` run failure.

## Never log

Secrets, tokens, connection strings with passwords, or full payloads. Log the payload URI instead.
See [security](security.md).

## Freshness

Per dataset: expected cadence (from its [source doc](../data/sources/README.md)) vs `max(period)` in `raw`,
and last successful run. dbt source freshness covers the warehouse side from M2.
