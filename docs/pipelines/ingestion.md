# Ingestion

Rules for the Python code that goes from the source to the `raw` schema.
What to preserve: [data-flow](../architecture/data-flow.md). What to validate: [contracts](../data/contracts.md).

## Properties every ingestion must have

| Property | Means |
|---|---|
| Deterministic | Same payload + same code = same `raw` rows |
| Idempotent | Rerun changes nothing unintended. See [idempotency](idempotency.md) |
| Observable | Emits run metadata and counts. See [observability](../engineering/observability.md) |
| Retryable | Transient failures are retried safely, within bounds |
| Testable | Network is injectable; parsing and validation are pure functions tested on fixtures |
| Reproducible | Warehouse `raw` can be rebuilt from preserved payloads, without the source |
| Backfillable | Any period can be requested. See [backfills](backfills.md) |

## Shape

```text
fetch(request) -> bytes          # the only network code
preserve(bytes, metadata)        # write-once
parse(bytes) -> records          # pure
validate(records) -> valid, quarantined   # pure, contract-driven
load(valid, quarantined, run)    # one DB transaction
```

This is a responsibility split, not a class hierarchy. Plain functions are fine.

## HTTP rules

- **Explicit timeout** on every request (connect and read). No library defaults.
- **Bounded retries** with exponential backoff and jitter, only for retryable errors (table below).
- **Rate limiting:** respect documented limits. When undocumented, be polite: sequential requests with a small delay. Public agency servers are not ours to load-test.
- **Identify the client** with a descriptive User-Agent including a project URL.
- **Validate the response**: status, content type, and non-empty body *before* preserving it as a success.
- **Useful failure messages** include dataset, period, URL (without secrets), status, and attempt count.

## Error classification

| Class | Examples | Action |
|---|---|---|
| Transient | Timeout, connection reset, 429, 502/503/504 | Retry with backoff up to N attempts, then fail |
| Permanent source/client | 400, 401/403, 404, 410 | Fail immediately; message names the likely cause |
| Validation | Contract break, empty or garbage payload | No retry (same bytes, same result). Fail or quarantine per [quality](../data/quality.md) |
| Application bug | Exceptions in our code | No retry. Fail with the traceback |

`500` is ambiguous. Retry it a small number of times.

As implemented for PSA (`phcol.psa.client`), each request gets at most **4 attempts**:

- **Transient** (timeouts, connect/read/reset errors, 429, 500/502/503/504):
  - Backoff with full jitter: a random wait of 0 to min(30 s, 2^(attempt−1) s).
  - A `Retry-After` header given in seconds replaces the backoff and is capped at 60 s.
  - Each retry logs `request_retry` at WARNING with the attempt and cause.
  - Pacing still keeps at least 1 s between attempts.
- **Error classes on failure:**
  - Exhausted retries → `source_unavailable`.
  - `cf-mitigated: challenge` on any status, or a 403 with an HTML body → `source_blocked`.
  - Any other non-200, including PXWeb's 404 → `source_rejected`.
  - Each failed request logs `request_failed` with its attempt count.

A `200` with an HTML error page is a validation failure, not a success.

**Status codes lie. Validate the body.** Observed on PSA PXWeb (see [psa.md](../data/sources/psa.md#identity-hazards-all-observed)):

- An invalid selection returns **200 with empty data**, which is caught by the row-count = selection-size check, not by the status.
- A malformed query or unknown variable returns **404 HTML**. Treat it as permanent (our query or the table changed), not "resource gone".
- A Cloudflare challenge returns **403 HTML**. It is permanent for an automated client. Fail with a message saying a bot challenge was hit, and don't retry.

## Don'ts

- Don't catch broad exceptions to keep going.
- Don't transform or clean values before `raw`, beyond parsing.
- Don't write to `raw` outside a transaction.
- Don't let a DAG, notebook, or script bypass this path.

## Recovery and replay

- Each payload is read back and checked before it is added to the run manifest. The manifest is
  written last; the complete manifest and every listed object's size and SHA-256 are checked again
  before parsing or loading. Incomplete landings fail as `landing_incomplete`, bad manifest
  structure as `invalid_manifest`, changed bytes as `landing_integrity_error`, and remote storage
  failures as `storage_unavailable`. Partial objects remain for diagnosis and are never loaded.
- The `raw_storage_completed` / `raw_storage_failed` events summarize verified landing writes
  (`stage="landing"`) and reads for load or replay (`stage="read"`) by backend, stage, duration, and known object/byte counts. They are operational logs only; the
  manifest, immutable payloads, and committed `raw.source_payload` metadata remain authoritative.
- Raw payload rows, quarantines, observation versions, and success metadata commit in one
  transaction. A load error rolls them all back; the separate failure update records the run as
  failed when PostgreSQL is available.
- If PostgreSQL is unavailable for both the load and failure update, the T0 run remains `running`;
  its outcome is unknown, so rerun the ingest.
- `phcol replay --run-uri <file:// or s3:// URI>` rebuilds from a verified landing with no source request. The legacy `--run-dir <path>` alias remains for filesystem runs. It is
  for rebuilding an empty or restored warehouse, not rewinding newer observations.
  Enforced: a replay whose payloads were fetched before the newest succeeded load for the dataset
  fails as `invalid_request` and changes nothing. Replay older landings oldest-first.
- `replay_of_run_id` records the source run ID without a local foreign key because the original
  run may belong to the database being rebuilt.

### DOE NCR ingestion

DOE currently uses a source-specific raw capture flow. Run one month with `--month`, or request an
inclusive bounded month range with `--start` and `--end`:

```powershell
uv run --env-file .env phcol ingest --dataset doe_ncr_retail_pump_prices --month 2026-08
uv run --env-file .env phcol ingest --dataset doe_ncr_retail_pump_prices --start 2026-07 --end 2026-09
```

The command creates `raw.ingestion_run(status='running')` before its first HTTP request, fetches the
DOE NCR archive, and lands each linked report whose stated period overlaps the requested calendar
months. Bounds are inclusive whole months. Reports are not inferred from a weekly cadence: the
manifest lists only actual archive links and records calendar intervals not covered by those report
periods. A range with no matching reports fails instead of becoming a silent successful empty run.

The archive is checked for repeated report URLs across the full listing before the requested range is
selected. Any URL repeated with duplicate or conflicting labels fails closed, including when only one
of those labels overlaps the requested range. The captured 2026-10-01 archive fixture contains this
condition, so ranges against that snapshot fail until DOE's listing no longer has the conflict.

Each PDF filename is derived from a SHA-256 prefix of its archive URL, so overlapping backfills can
compare `raw.source_payload.file_name` and payload hashes for the same link. The payload SHA-256
remains document-byte identity; it is not a business observation key. Manifests retain the full
link-to-file mapping. Capture summaries record report count, PDF bytes, total sequential request
duration, and the number of reports carrying ETag and Last-Modified headers. These measurements
describe that capture only; one run does not establish a stable revision cadence or justify a
latest-report watermark. Do not use HTTP validators as business identity.

Each PDF is parsed again from the checksum-verified landing. Parsed observations, source-payload
metadata, and successful run state commit in one PostgreSQL transaction after the complete landing
validates. A parser, database, or run-state failure rolls all three back; the failure update records
the run as failed when PostgreSQL is available. Versioning uses the DOE observation business key
documented in [doe.md](../data/sources/doe.md): equal values update `last_seen_run_id`, while changed
values or availability status create a new version. Range gaps remain metadata only; no observations
are invented for uncovered dates. There is no live DOE call in CI.

Replay takes the recorded landing URI and makes no DOE request:

```powershell
uv run --env-file .env phcol replay --dataset doe_ncr_retail_pump_prices --run-uri "file:///..."
```

DOE replay rechecks the archive-to-PDF link set, report periods, and landing SHA-256 values before
loading through the same versioned observation path. Both older one-month manifests and new
bounded-range manifests replay offline. Replaying an unchanged capture creates no duplicate current
observations and updates their `last_seen_run_id`; replay never contacts DOE. A DOE landing whose
payloads predate a newer successful DOE load is refused as `invalid_request` before payload metadata
or observations commit. Replay source snapshots oldest-first when rebuilding an empty database.
