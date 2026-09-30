# Backfills

Backfills are first-class. A historical backfill must never require editing production code.

## Interface

```text
ingest --dataset <name> --start <period> --end <period>
```

The CLI accepts **dataset + period range**. Incremental runs, backfills, and reruns use this same
application entry point (see [pipelines overview](overview.md#one-entry-point-per-dataset)). For the
scheduled PSA CPI pipeline, operators submit a range as one ordinary manual Airflow DAG run; see the
[Airflow backfill runbook](../runbooks/backfill.md).

## Rules

- **Idempotent.** Backfilling a range already loaded creates no duplicates (see
  [idempotency](idempotency.md)).
- **Chunked where the source requires it.** If the source limits the range per request, the pipeline
  splits it internally. Each chunk is its own preserved payload, and a failed chunk can be rerun
  alone.
- **Bounded by source availability.** A `start` earlier than the source's history is an error or a documented no-op, never a silent success. Availability comes from the [source doc](../data/sources/README.md).
- **Polite.** Large backfills respect rate limits (see [ingestion](ingestion.md#http-rules)).

## PSA CPI

- The source selects by **Year** and **Period** only, with no date-range filter. `start`/`end` (`YYYY-MM`) map to the covering Year labels plus a period filter. Codes are resolved **from labels via metadata on every run** (Year codes are positional and differ per table).
- Bounds must be real `YYYY-MM` months and `start <= end`. PXWeb cannot filter months in this dataset, so selected years widen to full calendar years; the resolved years are stored on successful run rows.
- The M1 CPI scope begins at 2026. An earlier `start` is rejected after metadata is fetched, and the failed run records `invalid_request`; earlier history belongs to the separate backcast tables. An `end` beyond the latest metadata year is clamped and logged.
- Range bounds come from the table's metadata (`0012M4ACP22`: 2018 → latest), while this milestone's selected scope begins at 2026. Earlier history lives in separate backcast tables (`0012M4ACP26`/`28`), which are separate datasets if ever needed.
- **Chunking:** stay within the advertised 1,000 cells per request even though it wasn't enforced when observed. Example: 5 geographies × 14 commodities × 13 periods × 1 year = 910 cells.
- **Pacing:** ≤ 1 request/s, far under the advertised 30 per 10 s. No concurrency.
- Because incremental runs are full scoped snapshots (see [incremental-loading](incremental-loading.md#psa-cpi)), a full-range backfill and a scheduled run are the **same call** with different bounds.

Replay uses `phcol replay --run-uri <file:// or s3:// URI>` to load a complete, checksum-valid
landing without HTTP. The legacy `--run-dir <path>` option remains an alias for local filesystem
runs. It creates a new `mode=replay` run and records the source run ID. Replay rebuilds a database;
it is not a rewind operation.

Airflow schedule backfill is not the PSA CPI data-range workflow. Historical Airflow intervals would
still query today's PSA snapshot; they do not represent historical source vintages. Trigger one
manual run with optional `start` and `end` (`YYYY-MM`) parameters instead. The application validates
the bounds and expands them to whole years. A successful run proceeds to dbt automatically. Use
Airflow task clearing or this project's replay command for recovery, not a schedule backfill.

## Interactions

| With | Behavior |
|---|---|
| Incremental loading | A backfill doesn't move the watermark backwards. The watermark is derived from data (`max(period)`), so it stays correct automatically. |
| Corrections/revisions | Backfilling a revised period records the revision as a new version, exactly like a lookback run. |
| Reruns | A rerun is a backfill of one run's range. No special code path. |
| Replay from raw payloads | Rebuilding `raw` from the landing zone needs no source calls. It is a separate mode of the same tested load path. |
| dbt | After a backfill, downstream incremental models must reprocess the affected periods. A full refresh is acceptable at this data volume. |
