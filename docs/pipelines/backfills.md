# Backfills

Backfills are first-class. A historical backfill must never require editing production code.

## Interface

```text
ingest --dataset <name> --start <period> --end <period>
```

Exact CLI syntax is decided in M1. The concept is fixed: **dataset + period range**. Incremental runs,
backfills, and reruns all use this same entry point (see [pipelines overview](overview.md#one-entry-point-per-dataset)).

## Rules

- **Idempotent.** Backfilling a range already loaded creates no duplicates (see [idempotency](idempotency.md)).
- **Chunked where the source requires it.** If the source limits the range per request, the pipeline splits it internally. Each chunk is its own preserved payload, and a failed chunk can be rerun alone.
- **Bounded by source availability.** A `start` earlier than the source's history is an error or a documented no-op, never a silent success. Availability comes from the [source doc](../data/sources/README.md).
- **Polite.** Large backfills respect rate limits (see [ingestion](ingestion.md#http-rules)).

## PSA CPI

- The source selects by **Year** and **Period** only, with no date-range filter. `start`/`end` (`YYYY-MM`) map to the covering Year labels plus a period filter. Codes are resolved **from labels via metadata on every run** (Year codes are positional and differ per table).
- Range bounds come from the table's metadata (`0012M4ACP22`: 2018 → latest). A `start` before 2018 is an **error**: earlier history lives in separate backcast tables (`0012M4ACP26`/`28`), which are separate datasets if ever needed.
- **Chunking:** stay within the advertised 1,000 cells per request even though it wasn't enforced when observed. Example: 5 geographies × 14 commodities × 13 periods × 1 year = 910 cells.
- **Pacing:** ≤ 1 request/s, far under the advertised 30 per 10 s. No concurrency.
- Because incremental runs are full scoped snapshots (see [incremental-loading](incremental-loading.md#psa-cpi)), a full-range backfill and a scheduled run are the **same call** with different bounds.

## Interactions

| With | Behavior |
|---|---|
| Incremental loading | A backfill doesn't move the watermark backwards. The watermark is derived from data (`max(period)`), so it stays correct automatically. |
| Corrections/revisions | Backfilling a revised period records the revision as a new version, exactly like a lookback run. |
| Reruns | A rerun is a backfill of one run's range. No special code path. |
| Replay from raw payloads | Rebuilding `raw` from the landing zone should need no source calls. It is a separate mode of the same load code (M1 decides the interface). |
| dbt | After a backfill, downstream incremental models must reprocess the affected periods. A full refresh is acceptable at this data volume. |
