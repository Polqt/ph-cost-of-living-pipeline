# M1B: PSA CPI vertical slice (extract → land → validate → normalize → versioned raw)

Status: ready-for-agent

> Spec for milestone M1B. Builds on M1A evidence in `docs/data/sources/psa.md` and the fixtures in
> `tests/fixtures/psa/`. Vocabulary follows `docs/project/glossary.md`.
> **Pending owner review before `/to-tickets`.** In particular, confirm the test seams (section "Test seams") and the
> open decisions (section "Decisions needing owner confirmation").
>
> Jev was **not available** in this session (no tool exposed). Every decision below comes from M1A
> evidence, the project docs, official library behavior, and engineering judgment. No Jev
> findings are claimed.

## Problem Statement

The owner wants trustworthy, replayable Philippine CPI data in a warehouse. M1A showed that the
PSA OpenSTAT API is usable but hostile to naive ingestion:

- value codes are positional and unstable
- invalid selections return HTTP 200 with empty data
- json-stat2 is broken
- labels drift between tables
- the same geography name means different areas in different geo-code vintages
- values are padded inconsistently
- there is no per-cell revision metadata

A simple "call API → dataframe → insert" script would silently load wrong, duplicated, or
misattributed data. Nobody could prove what PSA actually published, or when a value changed.

## Solution

A single command ingests the agreed PSA CPI scope for any period range:

- It fetches source-native payloads politely and with bounded retries.
- It lands every byte immutably on the local filesystem, with a manifest written last.
- It validates the payloads against the M1A contract, resolving positional codes from labels on every run.
- It normalizes the cells into observations with `Decimal` values.
- It records them in PostgreSQL as **versioned raw observations** in one transaction.

Reruns, overlapping backfills, and scheduled runs are the same call. They create new
versions only when PSA's numbers actually change (A→A no-op, A→B and A→B→A tracked correctly).
Every run, payload, version, and quarantined cell is traceable by `run_id`. Failures leave the
warehouse unchanged, and a rerun always recovers.

## User Stories

### Operator / engineer

1. As an engineer, I want to start PostgreSQL locally with one Docker Compose command, so that I can develop and test without installing Postgres.
2. As an engineer, I want to apply the database schema with one CLI command, so that a fresh database is ready in seconds.
3. As an engineer, I want to run `ingest` for the PSA CPI dataset with no dates, so that the full available scope is loaded or refreshed.
4. As an engineer, I want to run `ingest` with `--start`/`--end`, so that I can backfill or re-check a historical range without code changes.
5. As an engineer, I want scheduled runs and backfills to share one code path, so that a bug fixed in one is fixed in both.
6. As an engineer, I want a clear non-zero exit code on any failed run, so that a scheduler (cron now, Airflow later) can detect failure.
7. As an engineer, I want an invalid `--dataset`, a malformed date, or `start > end` rejected before any network call, so that mistakes are cheap.
8. As an engineer, I want a `start` earlier than the table's coverage rejected with a message naming the table's first period, so that I don't believe a silent success.
9. As an engineer, I want to replay a previously landed run into the database without calling PSA, so that I can rebuild raw from preserved payloads.
10. As an engineer, I want a runbook for local development, so that a newcomer can go from clone to loaded data by following steps.
11. As an engineer, I want a runbook for source schema changes, so that I know exactly what to do when the contract fails.

### Data integrity

12. As a data engineer, I want every HTTP response body stored byte-for-byte, so that any load can be audited against what PSA actually sent.
13. As a data engineer, I want the exact request body stored next to each response, so that a query can be reproduced.
14. As a data engineer, I want a manifest written only after every payload file is safely on disk, so that incomplete landings are recognizable and never loaded.
15. As a data engineer, I want positional PXWeb codes resolved from labels on every run, so that PSA reordering values can never misattribute data.
16. As a data engineer, I want the run to fail if the response row count differs from the requested selection size, so that PSA's silent 200-with-empty-data is caught.
17. As a data engineer, I want the run to fail if the table's variables change (missing, renamed, or additional), so that a grain change never loads silently.
18. As a data engineer, I want the run to fail if the table title no longer says `2018=100`, so that a rebase is never mixed into the series.
19. As a data engineer, I want the run to fail if any in-scope geography name or commodity code disappears, so that label drift is handled by a human.
20. As a data engineer, I want out-of-scope new labels only warned about, so that PSA adding a province doesn't break the national/regional pipeline.
21. As a data engineer, I want `..` stored as an explicit "not available" status with a null value, never zero, so that missing data is never mistaken for a price.
22. As a data engineer, I want malformed or non-positive values quarantined with a reason, so that isolated bad cells don't block good data, and are never silently dropped.
23. As a data engineer, I want the run to fail when quarantined cells exceed a threshold, so that a structural problem can't hide as many small rejections.
24. As a data engineer, I want a previously available value that becomes `..` quarantined instead of versioned, so that a suspicious source regression doesn't overwrite good data.
25. As a data engineer, I want values compared numerically, so that PSA's decimal padding changes (`97.200000000000` vs `97.2000000000000`) never create false revisions.
26. As a data engineer, I want an unchanged re-fetch (A→A) to create no new version, so that reruns don't grow history.
27. As a data engineer, I want a changed value (A→B) to create a new current version and supersede the old one, so that revisions are captured with when we first saw them.
28. As a data engineer, I want A→B→A to produce three versions with A current, so that a value returning to an earlier figure is not lost.
29. As a data engineer, I want the database to enforce exactly one current version per business key, so that application bugs cannot create two "truths".
30. As a data engineer, I want all database writes of a run committed atomically, so that a failure never leaves a half-loaded snapshot.
31. As a data engineer, I want concurrent runs of the same dataset serialized at load time, so that two overlapping runs can't race on current versions.
32. As a data engineer, I want `source_table_id` in the business key, so that "Region VI" before and after NIR's creation is never merged.
33. As a data engineer, I want business identity, source record version, ingestion event, and payload identity stored as distinct concepts, so that each question ("what is this?", "when did it change?", "which run?", "which bytes?") has one answer.

### Reliability

34. As an operator, I want explicit connect/read timeouts on every request, so that a hung PSA server can't hang the pipeline.
35. As an operator, I want timeouts, connection errors, 429, and 5xx retried with bounded exponential backoff and jitter, so that transient blips self-heal.
36. As an operator, I want 4xx (including PXWeb's 404-HTML for malformed queries) and Cloudflare challenges not retried, so that permanent problems fail fast with a useful message.
37. As an operator, I want `Retry-After` honored (capped), so that we cooperate with PSA's rate limiting.
38. As an operator, I want requests paced (≤ 1 per second) and chunked to the advertised 1,000-cell limit, so that we stay a polite client even though the limit isn't enforced today.
39. As an operator, I want an interrupted run (crash, Ctrl-C, network loss) to leave the database untouched and its landing folder marked incomplete, so that I can simply rerun.
40. As an operator, I want a rerun after any failure to converge to the same database state as an uninterrupted run, so that recovery needs no manual cleanup.
41. As an operator, I want a failed run recorded in `raw.ingestion_run` with an error class and message, so that failures are visible without reading logs.

### Observability

42. As an operator, I want structured logs where every line carries `run_id` and `dataset`, so that I can filter one run's story.
43. As an operator, I want run counts (cells received, new versions, superseded, unchanged, quarantined) persisted, so that I can see what each run changed.
44. As an operator, I want the table's `updated` stamp from the OpenSTAT listing recorded per run, so that I can correlate changes with PSA releases.
45. As an operator, I want no secrets or full payloads in logs, so that logs are safe to share.

### Maintainer / reviewer

46. As a maintainer, I want Ruff, mypy, and pytest to pass in CI on every push and PR, so that `main` stays green.
47. As a maintainer, I want integration tests against a real PostgreSQL in CI, so that constraints and transactions are actually proven.
48. As a maintainer, I want no live PSA calls in CI, so that builds are deterministic and don't load PSA.
49. As a maintainer, I want an opt-in live smoke test, so that I can detect PSA drift on demand.
50. As a reviewer, I want ADR-001/002/003 explaining the warehouse, landing layout, and revision strategy with evidence, so that I understand why the code looks the way it does.
51. As a maintainer, I want no multi-source framework or speculative abstraction, so that the code stays small enough to read in one sitting.

## Implementation Decisions

### Package structure

The owner explicitly requested file structure, so it is included here despite the template's default.

```text
pyproject.toml            # uv project: phcol package, ruff/mypy/pytest config
uv.lock
docker-compose.yml        # postgres only
.env.example
src/phcol/
    cli.py                # argparse: migrate | ingest | replay; exit codes
    settings.py           # pydantic-settings: DATABASE_URL, LANDING_ROOT
    errors.py             # error taxonomy (below)
    logs.py               # structured logging setup (stdlib only)
    http.py               # httpx client factory, pacing, retry/classification
    landing.py            # run folder, atomic file writes, manifest
    psa_cpi.py            # dataset scope constant + contract + request planning + parsing/normalization (pure)
    load.py               # PostgreSQL: run rows, payload rows, revision algorithm, quarantine (one tx)
    ingest.py             # ingest() and replay(): wires the above; the only orchestration
    migrate.py            # applies numbered SQL files, tracked in raw.schema_migration
    sql/001_raw_schema.sql
tests/
    fixtures/psa/…        # existing M1A fixtures (unchanged)
    fake_pxweb.py         # test double serving the verified PXWeb shapes (see Testing)
    test_psa_cpi.py       # contract / planning / parsing on real fixtures
    test_http.py
    test_landing.py
    test_ingest_integration.py
.github/workflows/ci.yml
docs/decisions/001-…md, 002-…md, 003-…md
docs/runbooks/local-development.md, source-schema-change.md
```

- **One package, flat modules.** No `sources/`, `connectors/`, base classes, or registries. `psa_cpi.py` may split into `psa_cpi_contract.py` / `psa_cpi_parse.py` if it passes ~400 lines. Not before.
- **Dependencies:** runtime `httpx`, `psycopg[binary]` (v3), `pydantic-settings`; dev `pytest`, `ruff`, `mypy`. No tenacity (the retry loop is ~30 lines), no ORM, no Polars (~33k cells of JSON don't need a dataframe), no migration framework.
- **Dataset scope** is one module-level constant in `psa_cpi.py`:
  - `dataset = "psa_cpi_2018_newgeo"`
  - `source_table_id = "0012M4ACP22"`
  - the table path under `DB/2M/PI/CPI/2018NEW/`
  - the 20 geography names (PHILIPPINES + 19 region-level)
  - the 14 commodity codes (`0`, `01`…`13`)
  - the expected title fragment `2018=100`

  The CLI accepts only this dataset name.

### Data flow

```text
cli ingest(dataset, start, end)
 └─ ingest()
     1. validate args; resolve dataset scope                       (no I/O)
     2. T0: insert ingestion_run(status=running)                   (autocommit)
     3. create landing run folder
     4. GET table listing  → land listing.json   (table 'updated' stamp)
     5. GET table metadata → land metadata.json
     6. validate metadata; resolve label→code; check coverage vs start/end   (pure)
     7. plan chunked query bodies (≤1000 cells each)                        (pure)
     8. for each chunk: land part-NNNN.request.json; POST; land part-NNNN.json
     9. write manifest.json LAST                                  ← landing complete
    10. load_landed_run(run folder)   ← reads bytes back from disk, never from memory
         a. parse + validate + normalize every part               (pure)
         b. T1: one transaction (see below)
 └─ on failure at any step: T2 records failure (best effort); exit 1
cli replay(run_dir) → new ingestion_run(mode=replay, replay_of=…) → step 10 only
```

Loading always goes from **disk, not memory**. This proves on every run that the landing alone is
sufficient to rebuild raw. It makes `replay` the same code path, and it costs one extra read of
about 1 MB.

### HTTP boundary (`http.py`)

- One `httpx.Client` per run, with `base_url` = `https://openstat.psa.gov.ph/PXWeb/api/v1/en/DB/` and a descriptive `User-Agent` containing the project URL.
- Timeouts: connect 10 s, read 60 s, write 10 s, pool 10 s. These are constants, not configuration.
- **Pacing:** at least 1.0 s between request starts. Sequential only.
- **Classification** happens on every response, before the body is trusted:

| Condition | Class | Retry |
|---|---|---|
| `httpx.TimeoutException`, `httpx.TransportError` (connect/reset) | transient | yes |
| 429, 500, 502, 503, 504 | transient | yes; honor `Retry-After` up to 60 s |
| 403 with `cf-mitigated: challenge` or HTML body | permanent (`source_blocked`) | no |
| 404 (PXWeb uses this for malformed query / unknown variable / missing table) | permanent (`source_rejected`) | no |
| other 4xx | permanent (`source_rejected`) | no |
| 200 but `Content-Type` not JSON | contract violation | no |

- **Retry policy:** max 4 attempts per request. Backoff = min(30 s, 2^(attempt−1) s) with full jitter. After exhaustion → `SourceUnavailable`.
- Only the transport lives here. `http.py` knows nothing about CPI.

### Raw landing (`landing.py`), per ADR-002

- Run folder: `<LANDING_ROOT>/source=psa/dataset=psa_cpi_2018_newgeo/extract_date=YYYY-MM-DD/run=<YYYYMMDDTHHMMSSZ>_<run_id>/`.
- `run_id` = UUIDv4 (stdlib). The UTC timestamp prefix makes folders sort by time. Python 3.13 has no stdlib UUIDv7, and one isn't worth a dependency.
- Files: `listing.json`, `metadata.json`, `part-NNNN.request.json`, `part-NNNN.json`, then `manifest.json`.
- **Atomic writes:** write `<name>.tmp`, fsync, rename. The folder is created exclusively, so an existing folder is an error and nothing is ever overwritten.
- **Manifest** (JSON, written last, atomically) contains:
  - `run_id`, dataset, source_table_id, requested start/end, resolved years
  - `created_at` (UTC)
  - per file: name, kind (`listing|metadata|request|data`), sha256, size, HTTP status, selected response headers (`Content-Type`, `Date`, `CF-RAY`), fetched_at, elapsed
  - `manifest_version`
- A folder **without `manifest.json` is incomplete.** `load_landed_run` refuses it, and it is kept as evidence and never deleted automatically.
- `load_landed_run` verifies every file's sha256 against the manifest before parsing. A mismatch raises `LandingCorrupt`.
- The landing root is git-ignored (`/data/`). **Fixtures are not landing data**, and the code never reads `tests/fixtures` outside tests.

### Validation and normalization boundary (`psa_cpi.py`, pure functions over bytes)

The M1A contract (`docs/data/sources/psa.md` § Source contract) is implemented as three pure steps.
Pydantic models parse the **structural shape** (metadata `variables[]`; data `columns`/`data[].key`/`values`).
Semantic rules are plain functions. Every violation raises `ContractViolation` with a rule id and
names the offending labels.

1. **`resolve_metadata(metadata_bytes, scope) → ResolvedTable`**. Contract checks 1–5. Builds label↔code maps for all four variables. Returns coverage (first/last year) and warnings for out-of-scope new labels.
2. **`plan_queries(resolved, start, end) → list[QueryPlan]`**:
   - Years covered by `[start, end]` are expanded to **whole years**, with all 13 periods including `Ave`.
   - Queries are chunked by year × geography groups so each chunk is ≤ 1,000 cells (5 geographies × 14 commodities × 13 periods = 910).
   - Each plan carries its expected cell set, in labels.
   - `start` before table coverage → `InvalidRequest`. `end` beyond coverage is clamped to the last year and logged.
3. **`parse_part(response_bytes, plan, resolved) → PartResult(observations, quarantined)`**:
   - Checks 6–10: BOM-tolerant JSON, 4 dimension columns plus exactly 1 contents column, **row count = plan cell count**, unique keys all within the plan.
   - Each value is `..` or matches the numeric regex.
   - Normalizes each cell into an `Observation`:
     - business key: `source_table_id, geography_name` (label with the leading dots stripped), `commodity_code` (prefix before `" - "`), `ref_year` (int), `ref_period` (`Jan`…`Dec` | `Ave`)
     - `value: Decimal | None`, `value_status: available | not_available`
     - `raw_value` (text as received), raw labels, positional codes (diagnostic only)
   - Malformed values and CPI ≤ 0 become `QuarantinedCell(rule, reason, raw row)`.

Check 11 (available → `..`) needs database state, so it runs in `load.py` inside T1.
The quarantine threshold is 1% of cells received **per run**. Exceeding it raises `QuarantineThresholdExceeded`.

### PostgreSQL, per ADR-001 (`load.py`, `sql/001_raw_schema.sql`)

Schema `raw`. PostgreSQL 17 in Docker Compose (bound to 127.0.0.1, credentials from `.env`, healthcheck).

| Table | Responsibility | Key constraints |
|---|---|---|
| `raw.schema_migration` | applied SQL files | PK `version` |
| `raw.ingestion_run` | **ingestion event**: one row per `ingest`/`replay` execution | PK `run_id` uuid; `status` ∈ running/succeeded/failed; `mode` ∈ ingest/replay; `replay_of_run_id` FK nullable; `finished_at` NOT NULL unless running; counts ≥ 0 |
| `raw.source_payload` | **raw payload identity**: one row per landed file of a *successfully loaded* run | PK `(run_id, file_name)`; `sha256` CHECK 64 hex; `kind` CHECK; `uri` NOT NULL |
| `raw.psa_cpi_observation_version` | **business identity + source record version** | PK `version_id` identity; business key columns NOT NULL; `ref_period` CHECK in 13 labels; `value_status` CHECK; CHECK `(value_status='available') = (value IS NOT NULL)`; CHECK `value > 0`; FKs to run for `first_seen_run_id`, `last_seen_run_id`, `superseded_by_run_id`; **partial UNIQUE on business key WHERE `superseded_by_run_id IS NULL`**; UNIQUE (business key, `first_seen_run_id`) |
| `raw.quarantine` | cells rejected by a run that otherwise **succeeded** | PK identity; `run_id` FK; `file_name`; `rule`; `reason`; nullable business key columns; `raw_record` jsonb NOT NULL |

`value` is unconstrained `numeric`. PostgreSQL numeric equality ignores scale padding, which matches
the `Decimal` comparison in Python.

### Transaction boundaries

- **T0** (autocommit, before any network call): insert `ingestion_run` with status `running`. This makes crashed or killed runs visible (a `running` row that never finishes).
- **T1** (single transaction, the whole database effect of a run):
  1. `pg_advisory_xact_lock(hashtext(dataset))` serializes concurrent loads of one dataset.
  2. Insert `source_payload` rows from the manifest.
  3. `COPY` normalized observations into a temp table (`ON COMMIT DROP`).
  4. Revision algorithm (next section), including check 11 → quarantine.
  5. Insert quarantine rows. Check the threshold, and raise if it is exceeded, which rolls back everything.
  6. Update the run to `succeeded` with its counts and `source_table_updated`.
- **T2** (on any failure, best effort, new connection): update the run to `failed` with `error_class`, `error_message`, `finished_at`. If T2 also fails (database down), log at ERROR. The row stays `running`, and the runbook explains that this means "outcome unknown, rerun".

Nothing is written to `raw.psa_cpi_observation_version` outside T1.

### Revision algorithm (ADR-003), against the **current** version only

For each business key in the snapshot (temp table `s`) versus the current version `c`
(`superseded_by_run_id IS NULL`):

| Case | Condition | Action |
|---|---|---|
| New key | no `c` | insert version (`first_seen = last_seen = run`) |
| Unchanged (A→A) | `c.value_status = s.value_status AND c.value IS NOT DISTINCT FROM s.value` | set `c.last_seen_run_id = run` |
| Regression | `c` available, `s` not_available | **quarantine** (rule `value_disappeared`); `c` untouched |
| Changed (A→B, `..`→value) | otherwise | set `c.superseded_by_run_id = run`, then insert a new version |

- Statement order within T1: quarantine regressions → supersede changed → insert new/changed → bump `last_seen` on unchanged. Superseding before inserting keeps the partial unique index satisfied.
- A→B→A therefore yields versions A (superseded by run2), B (superseded by run3), and A (current, first_seen run3).
- Keys in the database but **absent from the snapshot** are untouched. The snapshot only covers the requested years, and in-scope label disappearance is already a contract failure.
- `..`→value (a late publication) is recorded as an ordinary new version. Downstream (dbt, M2) can classify transitions as publication vs revision from `value_status`.

### Idempotency behavior

| Scenario | Result |
|---|---|
| Same command twice, source unchanged | 2 runs, 2 landing folders, 2 sets of payload rows; **0 new versions** on run 2; `last_seen` bumped |
| Overlapping backfills (2018–2020, then 2019–2026) | overlap years are unchanged → no new versions |
| Identical response bytes | same sha256 recorded twice (payload identity); still evidence of two fetches |
| Replay of run X | new run (mode `replay`); versions change only if raw differs from current (it won't, unless a later run changed them, in which case replay re-applies older values as a new change. **Documented: replay is for rebuilding an empty or restored database, not for rewinding**) |
| Concurrent identical runs | serialized by the advisory lock; the second finds everything unchanged |

### Backfill behavior

- `ingest --dataset psa_cpi_2018_newgeo [--start YYYY-MM] [--end YYYY-MM]`. Omitted bounds mean the table's full coverage. That is the normal scheduled mode, per the "full scoped snapshot" decision in `docs/pipelines/incremental-loading.md`.
- The range is expanded to whole years. The expansion is logged and stored on the run (`resolved_years`).
- `start` before 2018 → exit 2 with a message naming the backcast tables. Future `end` → clamped.
- Full scope ≈ 9 years × 4 chunks = 36 data requests plus 2 GETs, about 40 s with pacing.

### Error taxonomy (`errors.py`)

| Exception | `error_class` | Retried | Typical cause |
|---|---|---|---|
| `InvalidRequest` | `invalid_request` | no | bad CLI args, start before coverage (exit 2, no run row) |
| `SourceUnavailable` | `source_unavailable` | already retried | timeouts / 5xx / 429 exhausted |
| `SourceRejected` | `source_rejected` | no | 4xx, PXWeb 404-HTML |
| `SourceBlocked` | `source_blocked` | no | Cloudflare challenge |
| `ContractViolation` | `contract_violation` | no | any contract check 1–10 |
| `QuarantineThresholdExceeded` | `quarantine_threshold` | no | >1% cells rejected |
| `LandingError` / `LandingCorrupt` | `landing_failed` | no | disk full, existing folder, sha mismatch, missing manifest |
| psycopg errors | `database_failed` | no (the run is rerunnable) | connection loss, constraint violation |
| anything else | `internal_error` | no | bug; traceback logged |

CLI exit codes: `0` success, `1` run failed, `2` usage/invalid request.

### Logging and observability (`logs.py`)

- Stdlib `logging` with a small JSON formatter writing to stdout. `run_id` and `dataset` come from a `contextvars`-based filter.
- Events logged:
  - `run_started`, `request_sent`, `request_retry`, `request_failed`
  - `payload_landed` (file, sha256, bytes)
  - `manifest_written`, `contract_warning` (out-of-scope labels)
  - `validation_summary`, `load_committed` (counts), `run_failed` (error_class), `run_finished` (duration)
- Levels: INFO for milestones, WARNING for retries and handled oddities, ERROR for run failure.
- Never logged: DSN/password, request auth, full payloads (log the landing path instead).
- Persisted counts on `ingestion_run`: `cells_received`, `versions_inserted`, `versions_superseded`, `observations_unchanged`, `cells_quarantined`, `requests_made`, `source_table_updated`, `duration`.

### ADR decisions (written in M1B, status Proposed → Accepted on owner review)

- **ADR-001: PostgreSQL as the initial warehouse (vs DuckDB).**
  - Deciding factors: partial unique indexes and CHECK constraints enforce the revision invariants; transactional multi-writer safety for future Airflow; the advisory lock; first-class dbt and Metabase support.
  - Volume (~33k cells per snapshot) doesn't favor either.
  - Revisit if the project becomes single-user analytics only, or the volume ever needs columnar scans.
- **ADR-002: raw landing layout.**
  - Run-addressed, write-once, Hive-style `key=value` prefixes, and a manifest-last completeness marker, so the layout works identically on filesystem, MinIO, and S3 (no atomic directory rename is needed).
  - Source-native bytes plus request bodies. Never Parquet as raw.
  - Revisit at M3 (MinIO): only the root and the write mechanism change.
- **ADR-003: revision and idempotency strategy.**
  - Current-version comparison with numeric equality, run-based versioning, a partial unique index for one current version, and a regression quarantine.
  - Rejects content-hash-as-version (fails A→B→A and the padding drift).
  - Revisit after observing 2–3 real PSA releases (actual revision frequency), or if the scope grows ~30×.

### Runbooks (written in M1B, tested by following them once)

- `local-development.md`: prerequisites (uv, Docker) → `.env` from `.env.example` → `docker compose up -d` → `phcol migrate` → `phcol ingest` → verify with SQL → run tests.
- `source-schema-change.md`: symptom (`contract_violation`) → locate the run's landing folder → diff `metadata.json` against the fixture → update `psa.md` + scope/contract → add the new payload as a fixture → bump `contract_version` → rerun.

### Decisions needing owner confirmation

1. **`last_seen_run_id` bump on unchanged rows** (one UPDATE of ~33k rows per run). Recommended: yes. It proves "still published as of run X" and is cheap.
2. **Store `..` for unpublished future months** in the current year. Recommended: yes. It is source-native, never silently dropped, and `..`→value is a normal version.
3. **Whole-year expansion of `--start/--end`.** The PXWeb Year × Period selection is a cartesian product, so partial-year ranges can't be expressed in one query. Recommended: yes.
4. **`replay` command in M1B.** It is nearly free because loading always reads from disk. Recommended: include.
5. **T0 `running` row before network access.** Recommended: yes, for crash visibility.

## Testing Decisions

### What makes a good test here

Tests assert **observable outcomes**: CLI exit code, rows in `raw.*`, landing files, and log events
where they are the contract. They never assert on private helpers or on SQL text. A refactor that
keeps behavior must not break tests.

### Test seams (owner to confirm)

1. **Primary seam: `ingest()` / `replay()`**, the application function the CLI and later Airflow call. Integration tests drive it with an injected `httpx` transport, a `tmp_path` landing root, and a real PostgreSQL. Almost every failure scenario is tested here.
2. **HTTP transport** (`httpx.MockTransport`), the only external boundary faked. It is served by `tests/fake_pxweb.py`: a small responder that answers GET listing/metadata with the **real** metadata fixture bytes and answers data POSTs by generating PXWeb-`json`-shaped responses for the requested selection, from a mutable value table the test controls. The fake's output format is itself pinned by a test that parses the real `0012M4ACP22_data_sample.json` and the fake's response for the same selection through the same parser.
3. **Pure functions** in `psa_cpi.py` (`resolve_metadata`, `plan_queries`, `parse_part`), unit-tested directly on the real fixtures. This is cheap and precise for contract rules.

No other seams: no fake database, no mocking of `load.py` or `landing.py`.

### Scenario coverage

| Scenario | Seam | Assertion |
|---|---|---|
| Valid full-scope ingest | ingest | exit 0; versions = cells; manifest present; payload rows = files |
| Timeout then success | transport | request retried; run succeeds; retry logged |
| Temporary 503 ×2 then 200 | transport | succeeds; 3 attempts |
| 503 exhausted | transport | `source_unavailable`; no versions; run failed; landing lacks manifest |
| Permanent 404-HTML / 400 | transport | no retry (1 attempt); `source_rejected` |
| Cloudflare 403 challenge | transport | no retry; `source_blocked` |
| 429 with `Retry-After` | transport | waits (patched sleep) then succeeds |
| 200 + empty `data` | ingest | `contract_violation` (row count); nothing loaded |
| Malformed JSON / HTML body with 200 | ingest | `contract_violation` |
| Extra / missing / renamed variable in metadata | unit + ingest | `contract_violation` naming the variable |
| In-scope label removed / positions reordered | unit + ingest | removed → fail; reordered → loads correctly (codes re-resolved) |
| Out-of-scope label added | unit | warning, success |
| Title without `2018=100` | unit | fail |
| `..` values | unit + ingest | `not_available`, value NULL |
| Bad value / CPI ≤ 0 below threshold | ingest | quarantined rows with rule; run succeeds |
| Bad values above 1% | ingest | `quarantine_threshold`; nothing loaded |
| available → `..` | ingest (2 runs) | quarantined `value_disappeared`; current version unchanged |
| A→A | ingest ×2 | 0 new versions; `last_seen` = run 2 |
| A→B | ingest ×2 | 2 versions; one current = B |
| A→B→A | ingest ×3 | 3 versions; current = A with first_seen = run 3 |
| Padding change only (`97.20` vs `97.2`) | ingest ×2 | no new version |
| Partial raw write (crash mid-fetch) | ingest | transport raises after N parts → no manifest; DB unchanged; run failed |
| Landing file tampered | replay | `landing_failed` (sha mismatch) |
| PostgreSQL failure mid-T1 | ingest | test installs a trigger raising on the Nth insert → rollback: no versions, no payload rows, no quarantine; run `failed` with `database_failed` |
| Rerun after any failure above | ingest | converges to the same state as a clean run |
| Duplicate execution | ingest ×2 | identical version table; two run rows |
| Concurrent runs | ingest in 2 threads | both succeed; one current version per key (index holds) |
| One-current-version invariant | SQL | direct insert of a second current row violates the unique index |
| Backfill overlap | ingest (2018–2020, 2019–2026) | no duplicates; resolved_years stored |
| start < 2018 / start > end / bad format | CLI | exit 2; no run row; no network |
| Replay | replay into empty DB | same version set as the original run |

### Test infrastructure

- `pytest` markers: `integration` (needs `PHCOL_TEST_DATABASE_URL`) and `live` (real PSA; never in CI, run manually as a drift smoke check).
- Locally, integration tests **skip** with a clear reason if no test DB is configured. In CI they **fail** if it is missing (`CI=true`).
- Each integration test runs against a fresh schema (drop and re-migrate `raw` per test module; the data is tiny).
- `time.sleep` in the pacing/backoff code is injectable or monkeypatched, so tests don't wait.
- Prior art: none in the codebase (first code). Fixture conventions come from `tests/fixtures/psa/README.md`.

### CI (`.github/workflows/ci.yml`)

- Triggers: push and pull_request. `concurrency` cancels superseded runs.
- Job on ubuntu-latest, Python 3.13 via `astral-sh/setup-uv`, `uv sync --locked`:
  1. `ruff format --check`, 2. `ruff check`, 3. `mypy --strict src tests`, 4. `pytest -m "not live"`
  with a `postgres:17` service container and `PHCOL_TEST_DATABASE_URL` set.
- No secrets required, no deploy, no live PSA calls.

## Acceptance Criteria

1. `docker compose up -d && uv run phcol migrate && uv run phcol ingest --dataset psa_cpi_2018_newgeo` loads the full M1 scope from live PSA locally. This is verified once manually and recorded in the runbook.
2. Running the same command again creates **zero** new observation versions. `raw.ingestion_run` shows two succeeded runs.
3. The database rejects a second current version for any business key (tested).
4. The A→A, A→B, and A→B→A tests pass exactly as specified.
5. Every failure scenario in the table above leaves `raw.psa_cpi_observation_version`, `raw.source_payload`, and `raw.quarantine` unchanged, and records a failed run with the right `error_class`, where a DB connection exists.
6. Every landed run has a manifest whose sha256s match the files. Incomplete folders are never loaded.
7. `replay` of a landed run into an empty database reproduces the same version set without network access.
8. No positional code is used as identity anywhere. Reordering metadata values in the fake doesn't change the loaded data.
9. CI is green: Ruff, mypy (strict), and pytest including integration tests on Postgres.
10. ADR-001/002/003 and both runbooks exist, and the runbooks have been followed once successfully.
11. `docs/` is updated where implementation refined a decision (at least `psa.md` contract version and `idempotency.md`).
12. No BSP/DOE/dbt/Airflow/MinIO/Parquet code, and no generic source abstraction.

## Out of Scope

- BSP, DOE, and any second source or dataset (including YoY table `0012M4ACP23`, which is deferred to M2 reconciliation).
- dbt, staging, marts, and the published-vs-computed inflation reconciliation.
- Airflow or any scheduler; MinIO/S3; Parquet; Snowflake; Spark/Databricks; Metabase.
- Provinces, cities, and commodities below division level (a scope widening, later).
- Backcast and 2012-based tables.
- Automatic cleanup of incomplete landing folders or stale `running` runs.
- Alerting.
- Database roles and least privilege (a single local role for now; see `docs/engineering/security.md`).

## Further Notes

- **Owner action:** the PSA revision-policy text (the Technical Notes PDF behind Cloudflare) is still unread. It doesn't block M1B, because the design handles any revision frequency.
- After M1B ships, run `ingest` after the next two PSA releases (the PX `NEXT-UPDATE` said 2026-10-07) and diff the version counts. This is the evidence ADR-003 asks to revisit.
- The pipeline identifies itself in its User-Agent and paces requests. Keep it that way: Cloudflare sits in front of OpenSTAT, and being blocked is the biggest operational risk found in M1A.
