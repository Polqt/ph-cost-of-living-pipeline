# 03 — Tracer bullet: happy-path ingest

Parent spec: `../spec.md` (M1B), sections "Data flow", "HTTP boundary", "Raw landing", "Validation and normalization boundary", "PostgreSQL", "Transaction boundaries".

**What to build:** `phcol ingest --dataset psa_cpi_2018_newgeo [--start YYYY-MM] [--end YYYY-MM]` loads the agreed M1 scope end to end:
- **Scope:** PHILIPPINES + the 19 region-level geographies; ALL ITEMS + the 13 divisions; all years and all 13 periods of table `0012M4ACP22`.
- **Path:** fetch source-native payloads → land them immutably with a manifest written last → read them back from disk → normalize → record them as observation versions in PostgreSQL in one transaction.
- **Rerunning** with unchanged source data creates no new versions.

This is the thin, complete path. Retries, full contract failure handling, quarantine, and changed-value handling belong to later tickets. Here, anything unexpected simply fails the run.

**Blocked by:** 01 — Project foundation.

**Status:** done

- [x] The dataset scope is one explicit constant for this single dataset. There is no source registry, base class, or plugin mechanism.
- [x] **HTTP:** one client per run; explicit connect/read/write/pool timeouts; a descriptive User-Agent; at least 1 s between request starts; sequential requests; a non-JSON or non-200 response fails the run (classification is refined in 06).
- [x] The table listing (for its `updated` stamp) and the table metadata are fetched every run. **Positional codes are resolved from labels every run**, and no code is hardcoded.
- [x] Queries are planned as whole years × geography groups, each ≤ 1,000 cells. Each plan carries its expected cell set in labels.
- [x] **Landing:**
  - Run folder layout per ADR-002 (source/dataset/extract_date/run prefixes).
  - Listing, metadata, each request body, and each response are written byte-identical via temp-file + rename.
  - The folder is created exclusively (never overwritten).
  - The manifest (per-file sha256, size, HTTP status, selected headers, timings, requested and resolved range) is written **last**.
- [x] Loading reads the landed files back from disk and verifies their checksums against the manifest before parsing.
- [x] **Normalization:**
  - Business key = source table id, geography name (indentation stripped), commodity code (label prefix), year label, period label (`Jan`…`Dec`, `Ave`).
  - Value is a `Decimal`, or NULL with status `not_available` for `..`.
  - Raw value text, raw labels, and positional codes are kept.
- [x] Schema migration creates `raw.ingestion_run`, `raw.source_payload`, `raw.psa_cpi_observation_version` (with all CHECKs, FKs, the partial unique "one current version per key" index, and the unique key+first-seen-run), and `raw.quarantine` (table only; used in 08).
- [x] **Transactions:**
  - T0 inserts a `running` run before any network call.
  - T1 (single transaction, under a per-dataset advisory lock) inserts payload rows, COPYs the snapshot to a temp table, inserts new keys, bumps `last_seen_run_id` on unchanged keys, and marks the run succeeded with counts and the source table's `updated` stamp.
  - T2 marks the run failed with an error class and message, on a separate connection.
- [x] Log events: run_started, request_sent, payload_landed, manifest_written, validation_summary, load_committed, run_finished. Every line carries `run_id` and `dataset`.
- [x] A test-double PXWeb (served through the HTTP transport) answers listing and metadata with the **real** fixture bytes and generates `json`-format data responses for any selection from a test-controlled value table. A test proves its output parses identically to the real data-sample fixture for the same selection.
- [x] Unit tests on real fixtures: metadata resolution, query planning (cell limit, whole years), and parsing (`..`, BOM, 13-decimal padding).
- [x] Integration test: a full-scope ingest produces the expected number of versions, a manifest, and payload rows equal to the landed files.
- [x] Integration test: a second identical ingest creates 0 new versions, bumps `last_seen_run_id`, and leaves two succeeded runs.

## Implementation notes

- **Positional codes are not stored on version rows.** They stay preserved in the landed payload
  (request + response bytes), which is where diagnostics need them. On a version row they would
  go stale when PSA reorders codes while the value is unchanged. This deviates from the spec's
  "positional codes kept" and is recorded here deliberately.
- **User-Agent has no project URL yet.** The repo has no public remote; add the URL once it exists
  (docs/pipelines/ingestion.md HTTP rules).
- **Live check (2026-09-28):** `phcol ingest --start 2026-01 --end 2026-12` against real PSA gave
  6 requests, 3,640 cells (2,240 available, 1,400 `..` = Sep–Dec + Ave). A rerun produced 0 new versions.
- A temporary `UnsupportedRevision` guard fails the run on any changed value until ticket 04.
