# Observability

Goal: when a run fails or data looks wrong, an engineer can tell **what ran, on what, with what result**
without adding print statements.

## Run metadata (persisted)

Each ingestion run writes one row, in the same transaction as its data (see [idempotency](../pipelines/idempotency.md#transactions)).
Failed runs record their failure in a separate write after rollback.

| Field | |
|---|---|
| `run_id` | UUID, generated once per run |
| `pipeline`, `source`, `dataset` | Identity |
| `requested_start`, `requested_end` | Parameters |
| `started_at`, `finished_at`, `duration` | UTC |
| `status` | `succeeded` / `failed` |
| `records_received`, `records_loaded`, `records_quarantined`, `records_unchanged` | Counts. Received should equal loaded + quarantined + unchanged |
| `watermark_after` | Latest period now in `raw` |
| `payload_uri`, `payload_sha256` | Link to evidence |
| `error_class`, `error_message` | On failure (see [ingestion](../pipelines/ingestion.md#error-classification)) |

This table is the basis for freshness checks and future dashboards and alerts.

## Logging

- Structured (key=value or JSON), one logger per module, to stdout.
- Every log line in a run carries `run_id`, `dataset`.
- Log **events**, not function entry/exit: request sent/failed/retried, payload preserved, validation summary, load committed, run finished.
- Log levels: `INFO` milestones, `WARNING` unexpected but handled (unknown field, retry), `ERROR` run failure.

## Never log

Secrets, tokens, connection strings with passwords, or full payloads. Log the payload URI instead.
See [security](security.md).

## Freshness

Per dataset: expected cadence (from its [source doc](../data/sources/README.md)) vs `max(period)` in `raw`,
and last successful run. dbt source freshness covers the warehouse side from M2.
